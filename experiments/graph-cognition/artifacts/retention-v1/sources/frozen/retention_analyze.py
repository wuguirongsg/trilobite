"""E3b receipts, factorial learning matrices and resource accounting; J7 dependency required."""

import argparse
import csv
import gzip
import json
from pathlib import Path
import shutil

import numpy as np

from evidence_run import write
from paired_run import digest
import retention_run as run


def main():
    parser = argparse.ArgumentParser()
    for name in ('run', 'development', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    if not all(p.is_absolute() for p in (args.run, args.development, args.output)):
        parser.error('Absolute paths required')
    meta = json.loads((args.run / 'metadata.json').read_text()); run.validate_sources(meta)
    if not (args.run / 'verification.json').exists():
        parser.error('Review before archiving')
    args.output.mkdir(parents=True, exist_ok=False)
    for p in args.run.iterdir():
        if p.name in ('metadata.json', 'data.json.gz', 'results.json.gz', 'summary.json',
                      'gates.json', 'verification.json', 'coverage.json') or p.suffix == '.pt':
            shutil.copyfile(p, args.output / p.name)
    dev = args.output / 'development'; dev.mkdir()
    for p in args.development.iterdir():
        if p.name in ('metadata.json', 'data.json.gz', 'results.json.gz') or p.suffix == '.pt':
            shutil.copyfile(p, dev / p.name)
    write(args.output / 'preregistration.json', {'git_head': meta['git_head'],
        'source_sha256': meta['source_sha256'], 'base_sha256': meta['base_sha256'], 'config': meta['config']})
    summary = json.loads((args.run / 'summary.json').read_text())
    with gzip.open(args.run / 'results.json.gz', 'rt') as f:
        rows = json.load(f)
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = json.load(f)
    write(args.output / 'data_audit.json', {g: {'worlds': len(v),
        'initial_target_counts': [sum(w['labels'][0][w['target']] == c for w in v) for c in range(4)],
        'maximum_ticks': max(w['query_times'][-1] for w in v),
        'new_predicates': sorted({r for w in v for _, _, r in w['edges'] if r >= 2})}
        for g, v in data.items()})
    diagnostics = {}
    for mode in meta['config']['modes']:
        values = [r['models'][mode] for r in rows]
        diagnostics[mode] = {'seconds': [v['seconds'] for v in values],
            'total_parameters': [v['total_parameters'] for v in values],
            'feedback_queries_per_run': sum(s['feedback_queries'] for s in values[0]['stages']),
            'peak_memory_bytes': [max(t['memory_bytes'] for s in v['stages'] for t in s['trace']) for v in values],
            'reference_identified_after': [v['stages'][-1]['reference_identified_after'] for v in values],
            'reference_final_accuracy': {g: [v['stages'][-1]['reference'][g]['accuracy'] for v in values]
                                         for g in values[0]['stages'][-1]['reference']}}
    write(args.output / 'diagnostics.json', diagnostics)
    with (args.output / 'scores.csv').open('w') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['mode', 'stage', 'section', 'group', 'metric', 'mean', 'min_seed', 'max_seed'])
        for mode, value in summary['models'].items():
            for stage, sections in value['checkpoints'].items():
                for section, groups in sections.items():
                    for group, fields in groups.items():
                        for key, s in fields.items():
                            if s is not None:
                                writer.writerow([mode, stage, section, group, key, s['mean'], s['min'], s['max']])
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    modes = meta['config']['modes']
    names = ['Full / all replay', 'Full / past balanced', 'Relation / all replay', 'Relation / past balanced']
    colors = ['#64748b', '#dc2626', '#2563eb', '#059669']
    fig, axes = plt.subplots(2, 2, figsize=(13, 8))
    for mode, label, color in zip(modes, names, colors):
        cp = summary['models'][mode]['checkpoints']
        for ax, task in zip(axes[0], ('A', 'B')):
            points = range(4) if task == 'A' else range(5)
            values = [cp[str(k)]['new']['test/' + task]['sensitive_accuracy']['mean'] * 100 for k in points]
            ax.plot(list(points), values, marker='o', color=color, label=label)
            ax.set_title('Old valid rule ' + task + ': sensitive queries')
        axes[1, 0].plot(range(5), [cp[str(k)]['old']['combined']['six_correct']['mean'] * 100
                                 for k in range(5)], marker='o', color=color, label=label)
    axes[1, 0].set_title('J7 hardest regression: six answers correct')
    x = np.arange(3)
    for i, (mode, label, color) in enumerate(zip(modes, names, colors)):
        stats = [summary['models'][mode]['checkpoints']['4']['new']['corrected_cross/' + p]['joint_sensitive_accuracy']
                 for p in ('AB', 'BC', 'CA')]
        axes[1, 1].bar(x + (i - 1.5) * .19, [s['mean'] * 100 for s in stats], .18, label=label, color=color)
    axes[1, 1].set_xticks(x, ['AB', 'BC', 'CA']); axes[1, 1].set_title('Final unseen cooccurrence: jointly sensitive queries')
    for ax in axes.flat:
        ax.set_ylim(0, 105); ax.set_ylabel('%'); ax.grid(axis='y', alpha=.2); ax.set_axisbelow(True)
    for ax in (axes[0, 0], axes[0, 1], axes[1, 0]):
        ax.set_xticks(range(5), ['Before', 'A', 'B', 'C', 'A revised'])
    handles, labels = axes[0, 1].get_legend_handles_labels()
    fig.legend(handles, labels, loc='upper center', ncol=4, bbox_to_anchor=(.5, .96), frameon=False)
    fig.suptitle('E3b: replay policy x parameter isolation', fontsize=16)
    fig.text(.5, .015, 'Five pretrained seeds. Means. A-old is obsolete after revision; B and C remain valid.', ha='center')
    fig.tight_layout(rect=(0, .04, 1, .91)); fig.savefig(args.output / 'results.png', dpi=160); plt.close(fig)
    write(args.output / 'manifest.json', {'files': {str(p.relative_to(args.output)): digest(p)
        for p in args.output.rglob('*') if p.is_file()}, 'analysis_source_sha256': digest(Path(__file__))})


if __name__ == '__main__':
    main()
