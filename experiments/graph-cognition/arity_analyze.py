"""Posthoc archive and descriptive J6 comparisons, never used to select models."""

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
import paired_run
import arity_run as run


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--development', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not all(p.is_absolute() for p in (args.run, args.development, args.output)):
        parser.error('Absolute paths required')
    args.output.mkdir(parents=True, exist_ok=False)
    for name in ('metadata.json', 'data.json.gz', 'results.json.gz', 'summary.json', 'gates.json', 'verification.json'):
        shutil.copyfile(args.run / name, args.output / name)
    for p in args.run.glob('*.pt'):
        shutil.copyfile(p, args.output / p.name)
    dev = args.output / 'development'; dev.mkdir()
    for name in ('metadata.json', 'results.json.gz'):
        shutil.copyfile(args.development / name, dev / name)
    for p in args.development.glob('*.pt'):
        shutil.copyfile(p, dev / p.name)
    shutil.copyfile(run.ROOT / 'artifacts/arity-preregistration.json', args.output / 'preregistration.json')
    summary = json.loads((args.run / 'summary.json').read_text())
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = json.load(f)
    with gzip.open(args.run / 'results.json.gz', 'rt') as f:
        rows = json.load(f)
    audit = {}
    for name, examples in data.items():
        degrees = sorted({sum(b == i for _, b, _ in w['edges']) for w in examples for i, op in enumerate(w['ops']) if op})
        audit[name] = {'worlds': len(examples), 'indegrees': degrees,
            'initial_targets': [sum(w['labels'][0][w['target']] == c for w in examples) for c in range(4)],
            'target_ops': {str(op): sum(w['ops'][w['target']] == op for w in examples) for op in (1, 2, 3)},
            'maximum_ticks': max(w['query_times'][-1] for w in examples),
            'withdrawal_changes_target': sum(w['labels'][0][w['target']] != w['labels'][1][w['target']] for w in examples)}
    exact_duplicate = {}
    for variant in ('max_binary', 'max_mixed'):
        exact_duplicate[variant] = all(
            detail['pair_predictions'][g]['base'] == detail['pair_predictions'][g][kind]
            for row in rows for detail in [row['models'][variant]] for g in run.PAIRS for kind in ('duplicate1', 'duplicate2'))
    if not all(exact_duplicate.values()):
        raise ValueError('Max duplicate structural invariant failed')
    diagnostics = {'max_duplicate_full_node_outputs_identical': exact_duplicate,
        'all_node_memory_f1_min': min(s['memory_f1']['min'] for groups in summary['basic'].values() for s in groups.values()),
        'fit_development_seconds_formal_only': sum(d['seconds'] for row in rows for d in row['models'].values()),
        'posthoc_factorial_differences': {}}
    for group in run.GROUPS:
        stats = summary['basic']
        values = {v: np.array(stats[v][group]['six_correct']['per_seed']) for v in rows[0]['models']}
        diagnostics['posthoc_factorial_differences'][group] = {
            'mixed_minus_binary_sum': (values['sum_mixed'] - values['sum_binary']).tolist(),
            'mixed_minus_binary_max': (values['max_mixed'] - values['max_binary']).tolist(),
            'max_minus_sum_binary': (values['max_binary'] - values['sum_binary']).tolist(),
            'max_minus_sum_mixed': (values['max_mixed'] - values['sum_mixed']).tolist()}
    write(args.output / 'data_audit.json', audit)
    write(args.output / 'diagnostics.json', diagnostics)
    with (args.output / 'scores.csv').open('w') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['variant', 'group', 'metric', 'mean', 'min_seed', 'max_seed'])
        for section, groups in summary.items():
            for variant, group_stats in groups.items():
                for group, stats in group_stats.items():
                    if section == 'basic':
                        cases = {'basic': stats}
                    else:
                        cases = stats
                    for case, measurements in cases.items():
                        for metric, values in measurements.items():
                            if values is not None:
                                writer.writerow([variant, group + '/' + case, metric, values['mean'], values['min'], values['max']])
    variants = list(rows[0]['models'])
    colors = ['#64748b', '#2563eb', '#d97706', '#059669']
    labels = ['Sum / binary', 'Sum / mixed', 'Max / binary', 'Max / mixed']
    fig, axes = plt.subplots(2, 2, figsize=(13, 8))
    panels = [(axes[0, 0], 'basic', None, 'six_correct', list(run.GROUPS), 'Six answers correct'),
              (axes[0, 1], 'paired', 'neutral1', 'flip_rate', list(run.PAIRS), 'One neutral premise: answer changed'),
              (axes[1, 0], 'paired', 'duplicate1', 'flip_rate', list(run.PAIRS), 'One duplicate edge: answer changed'),
              (axes[1, 1], 'paired', 'neutral2', 'flip_rate', list(run.PAIRS), 'Two neutral premises: answer changed')]
    for ax, section, kind, metric, groups, title in panels:
        x = np.arange(len(groups))
        for i, (variant, color, label) in enumerate(zip(variants, colors, labels)):
            stats = [summary[section][variant][g] if kind is None else summary[section][variant][g][kind] for g in groups]
            vals = np.array([d[metric]['mean'] for d in stats]) * 100
            lo = vals - np.array([d[metric]['min'] for d in stats]) * 100
            hi = np.array([d[metric]['max'] for d in stats]) * 100 - vals
            ax.bar(x + (i - 1.5) * .19, vals, .18, color=color, label=label)
            ax.errorbar(x + (i - 1.5) * .19, vals, yerr=[lo, hi], fmt='none', ecolor='#111827', linewidth=.6, capsize=2)
        ax.axhline(70 if kind is None else 1, color='#dc2626', linestyle='--', linewidth=1)
        ax.set_xticks(x, [g.removeprefix('pair_') for g in groups], rotation=20 if kind is None else 0)
        ax.set_ylim(0, 105 if kind is None else 65); ax.set_title(title); ax.set_ylabel('%')
        ax.set_axisbelow(True); ax.grid(axis='y', alpha=.2)
    handles, legend_labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, legend_labels, loc='upper center', ncol=4, bbox_to_anchor=(.5, .96), frameon=False)
    fig.suptitle('J6: training fan-in coverage x aggregation structure', fontsize=16)
    fig.text(.5, .015, 'Five seeds. Whiskers: seed range (not confidence intervals). Red: frozen mean gate.', ha='center')
    fig.tight_layout(rect=(0, .04, 1, .91)); fig.savefig(args.output / 'results.png', dpi=160); plt.close(fig)
    files = {str(p.relative_to(args.output)): paired_run.digest(p) for p in args.output.rglob('*') if p.is_file()}
    write(args.output / 'manifest.json', {'files': files, 'analysis_source_sha256': paired_run.digest(Path(__file__))})


if __name__ == '__main__':
    main()
