"""J6 proof, identity, source and complete prediction replay checks."""

import argparse
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import subprocess

import torch
import evidence_worlds as worlds
from evidence_review import reference, validate_data
from evidence_run import score, write
import paired_run
import paired_worlds
import arity_run as run
import arity_worlds


def truth_check(data):
    for name, examples in data.items():
        for w in examples:
            for k, tick in enumerate(w.query_times):
                if w.labels[k] != reference(w, tick) or w.labels[k] != worlds.oracle(w, tick):
                    raise ValueError('Independent proof mismatch')
            if w.labels[0] != w.labels[2] or w.labels[1][w.memory] != 0:
                raise ValueError('Revision mismatch')
            if name.startswith(('train_', 'dev_')) and worlds.held(w):
                raise ValueError('Held composition leaked into supervised data')
    for group in run.PAIRS:
        for kind in paired_worlds.TRANSFORMS:
            for a, b in zip(data[group + '/base'], data[group + '/' + kind]):
                if a.labels != b.labels or a.events != b.events or a.query_times != b.query_times:
                    raise ValueError('Semantic pair changed')


def validate_sources(meta):
    for name, digest in meta['source_sha256'].items():
        if paired_run.digest(run.ROOT / name) != digest:
            raise ValueError('Source hash mismatch')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--development', type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute() or not args.development.is_absolute():
        parser.error('Absolute paths required')
    meta = json.loads((args.run / 'metadata.json').read_text())
    cfg = meta['config']; validate_sources(meta)
    for name, digest in meta['source_sha256'].items():
        blob = subprocess.check_output(['rtk', 'proxy', 'git', 'show',
                 meta['git_head'] + ':experiments/graph-cognition/' + name], cwd=run.ROOT)
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError('Frozen Git object mismatch')
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = {k: [worlds.EvidenceWorld(**v) for v in values] for k, values in json.load(f).items()}
    validate_data(meta, data); truth_check(data)
    validate_data(meta, arity_worlds.data(cfg, True))
    negative = {}
    for kind in ('actual_event', 'missing_key', 'source'):
        try:
            if kind == 'source':
                bad = deepcopy(meta); bad['source_sha256']['arity_run.py'] = '0' * 64; validate_sources(bad)
            elif kind == 'missing_key':
                bad = dict(data); del bad['train_binary']; validate_data(meta, bad)
            else:
                bad = deepcopy(data)
                bad['train_binary'][0].events[0][1] = (bad['train_binary'][0].events[0][1] + 1) % 3
                validate_data(meta, bad)
        except ValueError:
            negative[kind] = True
        else:
            raise ValueError('Integrity mutation was accepted')
    dev_meta = json.loads((args.development / 'metadata.json').read_text())
    if dev_meta['phase'] != 'development' or dev_meta['config'] != cfg or dev_meta['source_sha256'] != meta['source_sha256']:
        raise ValueError('Development identity changed')
    expected_dev = {'train_binary', 'train_mixed', 'dev_binary', 'dev_mixed'}
    if set(dev_meta['data_sha256']) != expected_dev:
        raise ValueError('Development constructed hidden data')
    for key in expected_dev:
        if dev_meta['data_sha256'][key] != meta['data_sha256'][key]:
            raise ValueError('Development data mismatch')
    with gzip.open(args.run / 'results.json.gz', 'rt') as f:
        rows = json.load(f)
    if [r['seed'] for r in rows] != cfg['seeds']:
        raise ValueError('Incomplete seed set')
    cached = {k: worlds.cache(v, cfg['batch_size']) for k, v in data.items() if not k.startswith(('train_', 'dev_'))}
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    checks, count, dev_equal = 0, 0, {}
    for row in rows:
        if set(row['models']) != set(cfg['variants']):
            raise ValueError('Incomplete conditions')
        for variant, detail in row['models'].items():
            checkpoint = torch.load(args.run / f"{variant}-{row['seed']}.pt", weights_only=True)
            if (checkpoint['seed'], checkpoint['variant'], checkpoint['config']) != (row['seed'], variant, cfg):
                raise ValueError('Checkpoint identity mismatch')
            model = run.build(variant); model.load_state_dict(checkpoint['state'])
            if row['seed'] == 0:
                dev = torch.load(args.development / f'{variant}-0.pt', weights_only=True)
                dev_equal[variant] = all(torch.equal(v, dev['state'][k]) for k, v in checkpoint['state'].items())
                if not dev_equal[variant]:
                    raise ValueError('Seed0 training diverged from development')
            for group in run.GROUPS:
                if score(model, cached[group], data[group]) != detail['test'][group]:
                    raise ValueError('Basic replay mismatch')
                checks += 1; count += len(data[group]) * 3 * data[group][0].n
            pair_scores, pair_pred = run.evaluate_pairs(model, cached, data)
            if pair_scores != detail['pairs'] or pair_pred != detail['pair_predictions']:
                raise ValueError('Paired replay mismatch')
            checks += len(run.PAIRS) * len(paired_worlds.TRANSFORMS)
            count += sum(len(data[g + '/' + k]) * 3 * data[g + '/' + k][0].n for g in run.PAIRS for k in paired_worlds.TRANSFORMS)
            for mode, saved in detail['interventions'].items():
                if score(model, cached['iid2'], data['iid2'], mode) != saved:
                    raise ValueError('Intervention replay mismatch')
                checks += 1; count += len(data['iid2']) * 3 * data['iid2'][0].n
            print(json.dumps({'replayed': True, 'seed': row['seed'], 'variant': variant}), flush=True)
    summary = run.summarize(rows, cfg)
    if summary != json.loads((args.run / 'summary.json').read_text()) or run.gates(summary, cfg) != json.loads((args.run / 'gates.json').read_text()):
        raise ValueError('Summary or gates mismatch')
    write(args.run / 'verification.json', {'checkpoint_count': len(rows) * len(cfg['variants']),
        'replayed_groups': checks, 'scalar_node_outputs': count, 'independent_truth_and_pairs': True,
        'frozen_git_sources': True, 'deterministic_regeneration': True, 'seed0_development_equal': dev_equal,
        'integrity_negative_controls': negative})


if __name__ == '__main__':
    main()
