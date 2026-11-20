"""Posthoc J5 descriptive summaries, exact controls and paired uncertainty."""

import argparse
import csv
import gzip
import json
from pathlib import Path
import shutil

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from evidence_run import write
import paired_run as run


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute() or not args.output.is_absolute():
        parser.error('Absolute paths required')
    args.output.mkdir(parents=True, exist_ok=False)
    for name in ('metadata.json', 'data.json.gz', 'results.json.gz', 'summary.json', 'gates.json', 'verification.json'):
        shutil.copyfile(args.run / name, args.output / name)
    shutil.copyfile(run.ROOT / 'artifacts/paired-preregistration.json', args.output / 'preregistration.json')
    with gzip.open(args.run / 'results.json.gz', 'rt') as f:
        rows = json.load(f)
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = json.load(f)
    summary = json.loads((args.run / 'summary.json').read_text())
    exact = {'all_base_outputs_identical_across_modes': True,
             'deduplicated_repeats_equal_base_all_nodes': True,
             'dedup_neutral_outputs_equal_original': True,
             'non_target_predictions_preserved': True}
    for row in rows:
        p = row['predictions']
        for group in data:
            base = p['original'][group]['base']
            for mode in run.MODES:
                exact['all_base_outputs_identical_across_modes'] &= p[mode][group]['base'] == base
                before = np.array(p[mode][group]['base'])
                mask = np.ones(before.shape, dtype=bool)
                for i, w in enumerate(data[group]['base']):
                    mask[i, :, w['target']] = False
                for changed in p[mode][group].values():
                    exact['non_target_predictions_preserved'] &= bool(np.array_equal(before[mask], np.array(changed)[mask]))
            for kind in ('duplicate1', 'duplicate2'):
                exact['deduplicated_repeats_equal_base_all_nodes'] &= p['deduplicate'][group][kind] == base
            for kind in ('neutral1', 'neutral2'):
                exact['dedup_neutral_outputs_equal_original'] &= p['deduplicate'][group][kind] == p['original'][group][kind]
    if not all(exact.values()):
        raise ValueError('Exact structural control failed')
    rng = np.random.default_rng(5850001)
    bootstrap = {}
    for group, cases in data.items():
        bootstrap[group] = {}
        for kind in ('duplicate1', 'duplicate2', 'neutral1', 'neutral2'):
            rates = {}
            for mode in run.MODES:
                rates[mode] = np.array([[np.mean([r['predictions'][mode][group]['base'][i][k][w['target']] !=
                                        r['predictions'][mode][group][kind][i][k][w['target']] for k in range(3)])
                                        for i, w in enumerate(cases['base'])] for r in rows])
            bootstrap[group][kind] = {}
            for mode in ('scale', 'degree', 'scale_degree'):
                difference = rates[mode] - rates['original']
                draws = [float(difference[rng.integers(len(rows), size=len(rows))][:,
                               rng.integers(len(cases['base']), size=len(cases['base']))].mean()) for _ in range(2000)]
                bootstrap[group][kind][mode] = {'mean_flip_delta': float(difference.mean()),
                    'exploratory_two_way_bootstrap_95': np.quantile(draws, [.025, .975]).tolist()}
    write(args.output / 'diagnostics.json', {'exact_controls': exact,
        'bootstrap_method': '2000 paired resamples of five model seeds and worlds; each world keeps its 3 phases together; exploratory, no multiplicity correction',
        'flip_delta_vs_original': bootstrap})
    with (args.output / 'scores.csv').open('w') as f:
        writer = csv.writer(f, lineterminator="\n")
        keys = ('target_f1', 'memory_f1', 'six_correct', 'pair_six_correct', 'flip_rate',
                'spoiled_given_base_correct', 'unknown_false_support', 'conflict_recall')
        writer.writerow(['mode', 'group', 'transform'] + list(keys))
        for mode, groups in summary.items():
            for group, cases in groups.items():
                for kind, scores in cases.items():
                    writer.writerow([mode, group, kind] + [scores[k]['mean'] for k in keys])
    fig, axes = plt.subplots(2, 2, figsize=(12, 8), sharey=True)
    colors = ['#4b5563', '#2563eb', '#d97706', '#9333ea', '#059669']
    labels = ['Original', 'Message scale', 'Degree clamp', 'Scale + degree', 'Exact-edge dedup']
    groups = ['iid', 'novel', 'deep']
    for ax, kind, title in zip(axes.flat, ('duplicate1', 'neutral1', 'duplicate2', 'neutral2'),
                               ('One duplicate edge', 'One neutral premise', 'Two duplicate edges', 'Two neutral premises')):
        x = np.arange(3)
        for i, (mode, color, label) in enumerate(zip(run.MODES, colors, labels)):
            vals = [summary[mode][g][kind]['flip_rate']['mean'] * 100 for g in groups]
            ax.bar(x + (i - 2) * .15, vals, .14, color=color, label=label)
        ax.axhline(1, color='#dc2626', linestyle='--', linewidth=1)
        ax.set_title(title); ax.set_xticks(x, ['Ordinary', 'Unseen composition', 'Deeper'])
        ax.set_axisbelow(True); ax.grid(axis='y', alpha=.2); ax.set_ylim(0, 65)
    for ax in axes[:, 0]:
        ax.set_ylabel('Target answer changed (%)')
    fig.suptitle('J5: truth stays identical; model answers can change', fontsize=16, y=.995)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, loc='upper center', bbox_to_anchor=(.5, .96), ncol=5, frameon=False)
    fig.text(.5, .015, 'Five frozen J4 models; 192 paired worlds/group. Red dashed line: frozen 1% gate. No retraining.', ha='center', fontsize=10)
    fig.tight_layout(rect=(0, .04, 1, .91)); fig.savefig(args.output / 'results.png', dpi=160); plt.close(fig)
    files = {p.name: run.digest(p) for p in args.output.iterdir() if p.is_file()}
    write(args.output / 'manifest.json', {'files': files, 'analysis_script_sha256': run.digest(Path(__file__)),
        'checkpoint_dependency': {'path': '../evidence-v1/checkpoints.tar.gz', 'sha256':
            json.loads((args.output / 'metadata.json').read_text())['config']['checkpoint_archive_sha256']}})


if __name__ == '__main__':
    main()
