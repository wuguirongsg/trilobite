"""J7 descriptive matched-world comparisons and self-contained evidence archive."""

import argparse
import csv
import gzip
import json
from pathlib import Path
import shutil

import numpy as np

import attention_run as run
from evidence_run import write
from paired_run import digest


def six_vector(examples, predictions):
    return np.array([all(p[k][node] == w['labels'][k][node]
        for k in range(3) for node in (w['memory'], w['target']))
        for w, p in zip(examples, predictions)], dtype=float)


def compare(rows, examples, config):
    result = {}
    # All seeds share worlds. Average seeds first; bootstrap worlds, not node outputs.
    for candidate in ('softmax_mixed', 'sigmoid_mixed'):
        result[candidate] = {}
        candidate_vectors = np.array([six_vector(examples, r['models'][candidate]['test']['combined']['predictions'])
                                      for r in rows])
        for baseline in ('max16_mixed', 'max18_mixed'):
            baseline_vectors = np.array([six_vector(examples, r['models'][baseline]['test']['combined']['predictions'])
                                         for r in rows])
            delta = candidate_vectors - baseline_vectors
            rng = np.random.default_rng(config['comparison_seed'])
            samples = []
            classes = np.array([w['labels'][0][w['target']] for w in examples])
            strata = [np.flatnonzero(classes == c) for c in range(4)]
            for _ in range(config['bootstrap_repeats']):
                index = np.concatenate([rng.choice(s, len(s), replace=True) for s in strata])
                samples.append(float(delta[:, index].mean()))
            # Four contrasts, Bonferroni 98.75% individual intervals, fixed seed panel.
            lo, hi = np.quantile(samples, [.00625, .99375])
            per_seed = delta.mean(1)
            result[candidate][baseline] = {'mean_difference': float(delta.mean()),
                'per_seed_difference': per_seed.tolist(), 'positive_seeds': int((per_seed > 0).sum()),
                'conditional_world_interval_9875': [float(lo), float(hi)],
                'bootstrap_worlds': len(examples), 'seed_count': len(rows),
                'note': 'Stratified paired worlds; conditional on these five training seeds.'}
    return result


def helpfulness(summary, comparisons, config):
    result = {}
    for v in ('softmax_mixed', 'sigmoid_mixed'):
        improvements = comparisons[v]
        correct = all(d['mean_difference'] >= config['help_gates']['combined_gain'] and
                      d['positive_seeds'] >= config['help_gates']['positive_seeds']
                      for d in improvements.values())
        retained = all(summary['basic'][v]['iid2']['six_correct']['mean'] >=
                       summary['basic'][b]['iid2']['six_correct']['mean'] - config['help_gates']['iid_drop_max']
                       for b in ('max16_mixed', 'max18_mixed'))
        neutral = all(summary['paired'][v][g][k]['flip_rate']['mean'] <=
                      config['help_gates']['neutral_ratio_max'] *
                      summary['paired']['max18_mixed'][g][k]['flip_rate']['mean']
                      for g in ('pair_novel', 'pair_deep') for k in ('neutral1', 'neutral2'))
        result[v] = {'combined_gain_and_seed_consistency': correct, 'iid_retained': retained,
                     'hard_neutral_flip_reduced': neutral,
                     'joint_pilot_help': correct and retained and neutral}
    return result


def main():
    parser = argparse.ArgumentParser()
    for name in ('run', 'development', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    if not all(p.is_absolute() for p in (args.run, args.development, args.output)):
        parser.error('Absolute paths required')
    meta = json.loads((args.run / 'metadata.json').read_text())
    run.validate_sources(meta)
    if not (args.run / 'verification.json').exists():
        parser.error('Run complete review before analysis')
    args.output.mkdir(parents=True, exist_ok=False)
    for name in ('metadata.json', 'data.json.gz', 'results.json.gz', 'summary.json', 'gates.json', 'verification.json'):
        shutil.copyfile(args.run / name, args.output / name)
    for p in args.run.glob('*.pt'):
        shutil.copyfile(p, args.output / p.name)
    dev = args.output / 'development'; dev.mkdir()
    for name in ('metadata.json', 'data.json.gz', 'results.json.gz'):
        shutil.copyfile(args.development / name, dev / name)
    for p in args.development.glob('*.pt'):
        shutil.copyfile(p, dev / p.name)
    write(args.output / 'preregistration.json', {'git_head': meta['git_head'],
        'config': meta['config'], 'source_sha256': meta['source_sha256']})
    summary = json.loads((args.run / 'summary.json').read_text())
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = json.load(f)
    with gzip.open(args.run / 'results.json.gz', 'rt') as f:
        rows = json.load(f)
    comparisons = compare(rows, data['combined'], meta['config'])
    write(args.output / 'comparisons.json', comparisons)
    write(args.output / 'helpfulness.json', helpfulness(summary, comparisons, meta['config']))
    audit = {name: {'worlds': len(values),
        'initial_target_counts': [sum(w['labels'][0][w['target']] == c for w in values) for c in range(4)],
        'indegrees': sorted({sum(b == i for _, b, _ in w['edges'])
            for w in values for i, op in enumerate(w['ops']) if op})}
        for name, values in data.items()}
    write(args.output / 'data_audit.json', audit)
    write(args.output / 'diagnostics.json', {v: {
        'parameters': [r['models'][v]['parameters'] for r in rows],
        'training_seconds': [r['models'][v]['seconds'] for r in rows],
        'latency': [r['models'][v]['latency'] for r in rows],
        'intervention_target_f1': {k: [r['models'][v]['interventions'][k]['target']['f1'] for r in rows]
                                  for k in rows[0]['models'][v]['interventions']}}
        for v in meta['config']['variants']})
    with (args.output / 'scores.csv').open('w') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['section', 'variant', 'group', 'case', 'metric', 'mean', 'min_seed', 'max_seed'])
        for section, groups in summary.items():
            for v, group_stats in groups.items():
                for group, stats in group_stats.items():
                    cases = {'basic': stats} if section == 'basic' else stats
                    for case, measurements in cases.items():
                        for key, value in measurements.items():
                            if value is not None:
                                writer.writerow([section, v, group, case, key, value['mean'], value['min'], value['max']])
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    variants = meta['config']['variants']
    labels = ['Max / 16', 'Max / 18', 'Softmax attention', 'Sigmoid gating']
    colors = ['#64748b', '#475569', '#2563eb', '#d97706']
    fig, axes = plt.subplots(2, 2, figsize=(13, 8))
    panels = [(axes[0, 0], 'basic', None, 'six_correct', list(run.GROUPS), 'Six answers correct'),
              (axes[0, 1], 'paired', 'neutral1', 'flip_rate', list(run.PAIRS), 'One neutral premise: answer changed'),
              (axes[1, 0], 'paired', 'duplicate1', 'flip_rate', list(run.PAIRS), 'One duplicate edge: answer changed'),
              (axes[1, 1], 'paired', 'neutral2', 'flip_rate', list(run.PAIRS), 'Two neutral premises: answer changed')]
    for ax, section, kind, metric, groups, title in panels:
        x = np.arange(len(groups))
        for i, (v, color, label) in enumerate(zip(variants, colors, labels)):
            stats = [summary[section][v][g] if kind is None else summary[section][v][g][kind] for g in groups]
            values = np.array([s[metric]['mean'] for s in stats]) * 100
            lo = values - np.array([s[metric]['min'] for s in stats]) * 100
            hi = np.array([s[metric]['max'] for s in stats]) * 100 - values
            ax.bar(x + (i - 1.5) * .19, values, .18, color=color, label=label)
            ax.errorbar(x + (i - 1.5) * .19, values, yerr=[lo, hi], fmt='none', ecolor='#111827', capsize=2, linewidth=.6)
        ax.axhline(70 if kind is None else 1, color='#dc2626', linestyle='--', linewidth=1)
        ax.set_xticks(x, [g.removeprefix('pair_') for g in groups], rotation=20 if kind is None else 0)
        ax.set_ylim(0, 105 if kind is None else max(10, ax.get_ylim()[1]))
        ax.set_title(title); ax.set_ylabel('%'); ax.set_axisbelow(True); ax.grid(axis='y', alpha=.2)
    handles, legend_labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, legend_labels, loc='upper center', ncol=4, bbox_to_anchor=(.5, .96), frameon=False)
    fig.suptitle('J7: relation-aware attention on the graph core', fontsize=16)
    fig.text(.5, .015, 'Five seeds. Whiskers: seed range, not confidence intervals. Red: frozen mean gate.', ha='center')
    fig.tight_layout(rect=(0, .04, 1, .91)); fig.savefig(args.output / 'results.png', dpi=160); plt.close(fig)
    write(args.output / 'manifest.json', {'files': {str(p.relative_to(args.output)): digest(p)
          for p in args.output.rglob('*') if p.is_file()}, 'analysis_source_sha256': digest(Path(__file__))})


if __name__ == '__main__':
    main()
