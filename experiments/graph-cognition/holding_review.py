"""Replay J3 from frozen source, check independent truth, then archive evidence."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

import numpy as np
import torch

from joint_evidence import reference
from joint_run import score, predict, write
import joint_worlds as base
import holding_worlds as worlds
from holding_run import ROOT, build, evaluate, summarize
from revision_evidence import gates as prior_gates


def validate_sources(metadata):
    for name, digest in metadata['source_sha256'].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise ValueError('Frozen source mismatch: ' + name)


def validate_data(metadata, data):
    for name, values in data.items():
        if base.fingerprint(values) != metadata['data_sha256'][name]:
            raise ValueError('Dataset hash mismatch: ' + name)


def gates(summary, thresholds):
    result = prior_gates(summary, thresholds)
    for variant, values in result.items():
        del values['passes']
        groups = summary[variant]
        values['six_mean'] = all(d['six_correct']['mean'] >= thresholds['six_correct_mean'] for d in groups.values())
        values['six_seed_floor'] = all(min(d['six_correct']['per_seed']) >= thresholds['each_seed_six_min'] for d in groups.values())
        values['hold_stability'] = all(max(d['hold_disagreement']['per_seed']) <= thresholds['hold_disagreement_max'] for d in groups.values())
        values['passes'] = all(values.values())
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute() or not args.output.is_absolute():
        parser.error('Paths must be absolute')
    metadata = json.loads((args.run / 'metadata.json').read_text())
    validate_sources(metadata)
    source_git = {}
    for name, digest in metadata['source_sha256'].items():
        blob = subprocess.check_output(['rtk', 'proxy', 'git', 'show',
                 metadata['git_head'] + ':experiments/graph-cognition/' + name], cwd=ROOT)
        source_git[name] = hashlib.sha256(blob).hexdigest() == digest
    if not all(source_git.values()):
        raise ValueError('Sources do not match frozen Git objects')
    config = metadata['config']
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = {k: [base.StreamGraph(**w) for w in v] for k, v in json.load(f).items()}
    validate_data(metadata, data)
    for name, values in data.items():
        for w in values:
            if reference(w) != base.oracle(w) or reference(w) != (w.memory_label, w.label):
                raise ValueError('Independent truth mismatch')
        if name.endswith(('_after', '_twice')):
            parent = name[:-6] if name.endswith('_after') else name[:-6] + '_after'
            for a, b in zip(data[parent], values):
                if a.events != b.events[:len(a.events)] or a.label == b.label or a.memory_label == b.memory_label:
                    raise ValueError('Invalid appended-history revision')
    for name, values in data.items():
        if name.endswith('_hold'):
            for a, b in zip(data[name[:-5]], values):
                if a.events != b.events[:len(a.events)] or (a.memory_label, a.label) != (b.memory_label, b.label):
                    raise ValueError('Invalid no-event hold pair')
    groups = metadata['test_groups']
    cached = {k: worlds.cache(v, config['batch_size']) for k, v in data.items() if k.split('_after')[0].split('_twice')[0].split('_hold')[0] in groups}
    rows = json.loads((args.run / 'results.json').read_text())
    if [r['seed'] for r in rows] != config['seeds']:
        raise ValueError('Incomplete seeds')
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    checks, answers = [], 0
    for row in rows:
        if set(row['models']) != set(config['variants']):
            raise ValueError('Incomplete variants')
        for variant, details in row['models'].items():
            checkpoint = torch.load(args.run / f"{variant}-{row['seed']}.pt", weights_only=True)
            if (checkpoint['variant'], checkpoint['seed'], checkpoint['config']) != (variant, row['seed'], config):
                raise ValueError('Checkpoint identity mismatch')
            model = build(variant)
            model.load_state_dict(checkpoint['state'])
            for g in groups:
                result = evaluate(model, cached, data, g)
                if result != details['test'][g]:
                    raise ValueError(f'Replay mismatch: {variant}/{row["seed"]}/{g}')
                checks.append([variant, row['seed'], g, 'three-times-plus-hold'])
                answers += 8 * len(data[g])
            for mode, saved in details['interventions'].items():
                if score(model, cached['iid'], data['iid'], intervention=mode) != saved:
                    raise ValueError('Intervention replay mismatch')
                checks.append([variant, row['seed'], 'iid', mode])
                answers += 2 * len(data['iid'])
            renamed = [worlds.renamed(w, 3000000 + i) for i, w in enumerate(data['iid'])]
            pred = predict(model, worlds.cache(renamed, config['batch_size']))
            if pred != details['test']['iid']['predictions'] or details['rename_disagreements'] != 0:
                raise ValueError('Renaming disagreement')
            checks.append([variant, row['seed'], 'iid', 'renamed'])
            answers += 2 * len(renamed)
    summary = summarize(rows, groups)
    if summary != json.loads((args.run / 'summary.json').read_text()):
        raise ValueError('Summary mismatch')
    # Exercise the actual validation routines on intentionally corrupted metadata.
    bad = json.loads(json.dumps(metadata))
    bad['source_sha256']['holding_models.py'] = '0' * 64
    try:
        validate_sources(bad)
    except ValueError:
        pass
    else:
        raise ValueError('Source tampering was not rejected')
    bad = json.loads(json.dumps(metadata))
    bad['data_sha256']['train_short'] = '0' * 64
    try:
        validate_data(bad, data)
    except ValueError:
        pass
    else:
        raise ValueError('Data tampering was not rejected')
    args.output.mkdir(parents=True, exist_ok=False)
    for name in ('metadata.json', 'summary.json', 'data.json.gz'):
        shutil.copyfile(args.run / name, args.output / name)
    with gzip.open(args.output / 'results.json.gz', 'wb') as f:
        f.write((args.run / 'results.json').read_bytes())
    with tarfile.open(args.output / 'checkpoints.tar.gz', 'w:gz') as f:
        for p in sorted(args.run.glob('*.pt')):
            f.add(p, arcname=p.name)
    with gzip.open(args.output / 'run.log.gz', 'wb') as f:
        f.write((args.run / 'run.log').read_bytes())
    with gzip.open(args.output / 'development.log.gz', 'wb') as f:
        f.write((ROOT / 'artifacts/runs/holding-development/run.log').read_bytes())
    shutil.copyfile(ROOT / 'artifacts/holding-preregistration.json', args.output / 'preregistration.json')
    write(args.output / 'verification.json', {'checks': checks, 'answer_predictions': answers,
          'source_git_objects_match': source_git, 'reference_matches': True, 'prefixes_match': True,
          'source_tampering_rejected': True, 'data_tampering_rejected': True})
    write(args.output / 'gates.json', gates(summary, config['gates']))
    os.environ.setdefault('MPLCONFIGDIR', '/private/tmp/trilobite-graph-e1-matplotlib')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plot_groups = ['iid', 'path', 'combined', 'extreme_combined', 'silent']
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.8), layout='constrained')
    colors = ['#8898a5', '#347e91', '#d69b3a', '#7756aa']
    for i, (variant, values) in enumerate(summary.items()):
        for ax, metric in zip(axes, ('reasoning_f1', 'revision_four_correct', 'first_fact_after_both')):
            ax.bar(np.arange(len(plot_groups)) + (i - 1.5) * .18,
                   [values[g][metric]['mean'] for g in plot_groups], .17,
                   yerr=[values[g][metric]['std'] for g in plot_groups], color=colors[i], capsize=2, label=variant)
            ax.set_xticks(np.arange(len(plot_groups)), plot_groups, rotation=25)
            ax.set_ylim(0, 1.08)
            ax.spines[['top', 'right']].set_visible(False)
            ax.grid(axis='y', alpha=.15)
            ax.set_axisbelow(True)
    for ax, title in zip(axes, ('Relation macro-F1', 'Before + revised: all 4 correct', 'First late fact: both after correct')):
        ax.set_title(title)
    axes[0].set_ylabel('Mean ± training-seed SD')
    handles, labels = axes[2].get_legend_handles_labels()
    fig.legend(handles, labels, loc='lower center', bbox_to_anchor=(.5, -.07), ncol=4)
    fig.savefig(args.output / 'results.png', dpi=180, bbox_inches='tight')
    plt.close(fig)
    write(args.output / 'manifest.json', {'files_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
          for p in args.output.iterdir() if p.is_file()}})
    print(json.dumps({'verified_checkpoints': 20, 'replay_groups': len(checks), 'answer_predictions': answers,
                      'gates': gates(summary, config['gates'])}), flush=True)


if __name__ == '__main__':
    main()
