"""Independent proof reference, replay, frozen-source verification and archive."""

import argparse
from functools import lru_cache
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
import evidence_worlds as worlds
from evidence_run import ROOT, build, score, predict, summarize, write


def reference(w, tick):
    """Backward proof for positive/negative support; no forward truth-table calls."""
    facts = {}
    for node, value in w.events[:tick]:
        if node >= 0:
            facts[node] = value
    parents = [[] for _ in range(w.n)]
    for a, b, relation in w.edges:
        parents[b].append((a, relation))

    @lru_cache(None)
    def prove(node, positive):
        if w.ops[node] == 0:
            state = facts.get(node, 0)
            return state in ((1, 3) if positive else (2, 3))
        values = [prove(a, not positive if r else positive) for a, r in parents[node]]
        if w.ops[node] == 1:
            return all(values) if positive else any(values)
        if w.ops[node] == 2:
            return any(values) if positive else all(values)
        if w.ops[node] == 3:
            return any(values)
        raise ValueError('Unsupported proof operator')
    # Arithmetic encoding deliberately differs from the forward bit-table lookup.
    return [int(prove(i, True)) + 2 * int(prove(i, False)) for i in range(w.n)]


def gates(summary, limits):
    result = {}
    for variant, groups in summary.items():
        def meets(key, limit, maximum=False):
            values = [d[key] for d in groups.values() if d[key] is not None]
            return bool(values) and all(v['mean'] <= limit if maximum else v['mean'] >= limit for v in values)
        tests = {k: meets(k, limits['mean_' + k]) for k in ['memory_f1', 'target_f1', 'six_correct',
            'withdraw_changed_accuracy', 'restore_accuracy', 'redundant_accuracy', 'conflict_recall']}
        tests['unknown'] = meets('unknown_false_definite', limits['mean_unknown_false_definite_max'], maximum=True)
        tests['seed_floor'] = all(min(d[k]['per_seed']) >= limits['seed_floor_f1_and_six']
                                  for d in groups.values() for k in ['memory_f1', 'target_f1', 'six_correct'])
        tests['passes'] = all(tests.values())
        result[variant] = tests
    return result


def validate_data(metadata, data):
    if set(metadata['data_sha256']) != set(data):
        raise ValueError('Dataset key mismatch')
    for name, examples in data.items():
        if worlds.fingerprint(examples) != metadata['data_sha256'][name]:
            raise ValueError('Dataset hash mismatch: ' + name)


def validate_sources(metadata):
    for name, digest in metadata['source_sha256'].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise ValueError('Source hash mismatch: ' + name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute() or not args.output.is_absolute():
        parser.error('Paths must be absolute')
    meta = json.loads((args.run / 'metadata.json').read_text())
    validate_sources(meta)
    source_git = {}
    for name, digest in meta['source_sha256'].items():
        blob = subprocess.check_output(['rtk', 'proxy', 'git', 'show',
                    meta['git_head'] + ':experiments/graph-cognition/' + name], cwd=ROOT)
        source_git[name] = hashlib.sha256(blob).hexdigest() == digest
    if not all(source_git.values()):
        raise ValueError('Frozen source does not match Git objects')
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = {k: [worlds.EvidenceWorld(**w) for w in v] for k, v in json.load(f).items()}
    validate_data(meta, data)
    for examples in data.values():
        for w in examples:
            for phase, tick in enumerate(w.query_times):
                if reference(w, tick) != w.labels[phase] or worlds.oracle(w, tick) != w.labels[phase]:
                    raise ValueError('Independent proof mismatch')
            if w.labels[0] != w.labels[2] or w.labels[1][w.memory] != 0:
                raise ValueError('Retraction/restoration mismatch')
    groups = [g for g in data if g not in ['train', 'dev']]
    cfg = meta['config']
    rows = json.loads((args.run / 'results.json').read_text())
    if [r['seed'] for r in rows] != cfg['seeds']:
        raise ValueError('Incomplete seeds')
    cached = {g: worlds.cache(data[g], cfg['batch_size']) for g in groups}
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    checks, answers = [], 0
    for row in rows:
        if set(row['models']) != set(cfg['variants']):
            raise ValueError('Incomplete conditions')
        for variant, detail in row['models'].items():
            checkpoint = torch.load(args.run / f"{variant}-{row['seed']}.pt", weights_only=True)
            if (checkpoint['variant'], checkpoint['seed'], checkpoint['config']) != (variant, row['seed'], cfg):
                raise ValueError('Checkpoint identity mismatch')
            model = build(variant)
            model.load_state_dict(checkpoint['state'])
            for group in groups:
                if score(model, cached[group], data[group]) != detail['test'][group]:
                    raise ValueError('Replay mismatch')
                checks.append([variant, row['seed'], group])
                answers += len(data[group]) * 3 * 32
            for mode, saved in detail['interventions'].items():
                if score(model, cached['iid'], data['iid'], mode) != saved:
                    raise ValueError('Intervention mismatch')
                checks.append([variant, row['seed'], mode])
                answers += len(data['iid']) * 3 * 32
            renamed = [worlds.renamed(w, np.random.default_rng(5000000 + i).permutation(w.n).tolist())
                       for i, w in enumerate(data['iid'])]
            pred = predict(model, worlds.cache(renamed, cfg['batch_size']))
            saved = detail['test']['iid']['predictions']
            for i, (w, v) in enumerate(zip(data['iid'], renamed)):
                if any(pred[i][k][v.memory] != saved[i][k][w.memory] or
                       pred[i][k][v.target] != saved[i][k][w.target] for k in range(3)):
                    raise ValueError('Renaming disagreement')
            if detail['rename_query_disagreements'] != 0:
                raise ValueError('Saved renaming disagreement')
            checks.append([variant, row['seed'], 'renamed_queries'])
            answers += len(data['iid']) * 6
    summary = summarize(rows, cfg, groups)
    if summary != json.loads((args.run / 'summary.json').read_text()):
        raise ValueError('Summary mismatch')
    # Assert that the probe really mutates an existing dataset, unlike old J3.
    probe = 'train'
    assert probe in data and probe in meta['data_sha256']
    bad = json.loads(json.dumps(meta))
    bad['data_sha256'][probe] = '0' * 64
    try:
        validate_data(bad, data)
    except ValueError:
        pass
    else:
        raise ValueError('Actual data corruption not rejected')
    bad = json.loads(json.dumps(meta))
    bad['source_sha256']['evidence_models.py'] = '0' * 64
    try:
        validate_sources(bad)
    except ValueError:
        pass
    else:
        raise ValueError('Source corruption not rejected')
    args.output.mkdir(parents=True, exist_ok=False)
    for name in ['metadata.json', 'summary.json', 'data.json.gz']:
        shutil.copyfile(args.run / name, args.output / name)
    with gzip.open(args.output / 'results.json.gz', 'wb') as f:
        f.write((args.run / 'results.json').read_bytes())
    with tarfile.open(args.output / 'checkpoints.tar.gz', 'w:gz') as f:
        for p in sorted(args.run.glob('*.pt')):
            f.add(p, arcname=p.name)
    with gzip.open(args.output / 'run.log.gz', 'wb') as f:
        f.write((args.run / 'run.log').read_bytes())
    with gzip.open(args.output / 'development.log.gz', 'wb') as f:
        f.write((ROOT / 'artifacts/runs/evidence-development/run.log').read_bytes())
    shutil.copyfile(ROOT / 'artifacts/evidence-preregistration.json', args.output / 'preregistration.json')
    write(args.output / 'verification.json', {'checks': checks, 'all_node_and_query_predictions': answers,
          'git_objects_match': source_git, 'proof_reference_matches': True,
          'data_hash_corruption_rejected': True, 'source_hash_corruption_rejected': True})
    verdicts = gates(summary, cfg['gates'])
    write(args.output / 'gates.json', verdicts)
    os.environ.setdefault('MPLCONFIGDIR', '/private/tmp/trilobite-graph-e1-matplotlib')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.8), layout='constrained')
    colors = ['#9ba5ad', '#d69b3a', '#347e91', '#7756aa']
    for i, variant in enumerate(cfg['variants']):
        for ax, key in zip(axes, ['target_f1', 'six_correct', 'unknown_false_definite']):
            values = summary[variant]
            ax.bar(np.arange(len(groups)) + (i - 1.5) * .18,
                   [values[g][key]['mean'] for g in groups], .17,
                   yerr=[values[g][key]['std'] for g in groups], color=colors[i], capsize=2, label=variant)
            ax.set_xticks(np.arange(len(groups)), groups, rotation=25)
            ax.set_ylim(0, 1.08)
            ax.spines[['top', 'right']].set_visible(False)
            ax.grid(axis='y', alpha=.15)
            ax.set_axisbelow(True)
    for ax, title in zip(axes, ['Target four-state F1', 'Initial + withdrawn + restored: all 6 correct', 'Unknown reported as definite (lower is better)']):
        ax.set_title(title)
    axes[0].set_ylabel('Mean ± training-seed SD')
    handles, labels = axes[2].get_legend_handles_labels()
    fig.legend(handles, labels, loc='lower center', bbox_to_anchor=(.5, -.07), ncol=4)
    fig.savefig(args.output / 'results.png', dpi=180, bbox_inches='tight')
    plt.close(fig)
    write(args.output / 'manifest.json', {'files_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
          for p in args.output.iterdir() if p.is_file()}})
    print(json.dumps({'checkpoints': 20, 'replay_groups': len(checks), 'predictions': answers, 'gates': verdicts}), flush=True)


if __name__ == '__main__':
    main()
