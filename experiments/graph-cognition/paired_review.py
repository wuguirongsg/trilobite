"""J5 independent truth checks, full replay and integrity verification."""

import argparse
from copy import deepcopy
import gzip
import json
from pathlib import Path
import subprocess

import torch
import evidence_worlds as worlds
from evidence_review import reference
from evidence_run import predict, write
import paired_worlds as pairs
import paired_run as run


def validate(meta, data):
    actual = {g: {k: worlds.fingerprint(v) for k, v in cases.items()} for g, cases in data.items()}
    if actual != meta['data_sha256']:
        raise ValueError('Dataset hash or key mismatch')
    for cases in data.values():
        if set(cases) != set(pairs.TRANSFORMS):
            raise ValueError('Missing pair member')
        if any(len(v) != len(cases['base']) for v in cases.values()):
            raise ValueError('Pair count mismatch')
        for i, base in enumerate(cases['base']):
            for kind, examples in cases.items():
                v = examples[i]
                for key in ('events', 'query_times', 'ops', 'sources', 'memory', 'target'):
                    if getattr(v, key) != getattr(base, key):
                        raise ValueError('Pair differs outside edge multiset')
                for k, tick in enumerate(v.query_times):
                    if reference(v, tick) != v.labels[k] or worlds.oracle(v, tick) != v.labels[k]:
                        raise ValueError('Independent truth mismatch')
                    if v.labels[k] != base.labels[k]:
                        raise ValueError('Pair truth changed')


def validate_sources(meta):
    for name, digest in meta['source_sha256'].items():
        if run.digest(run.ROOT / name) != digest:
            raise ValueError('Source hash mismatch')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute():
        parser.error('Absolute path required')
    meta = json.loads((args.run / 'metadata.json').read_text())
    validate_sources(meta)
    import hashlib
    for name, digest in meta['source_sha256'].items():
        blob = subprocess.check_output(['rtk', 'proxy', 'git', 'show',
                 meta['git_head'] + ':experiments/graph-cognition/' + name], cwd=run.ROOT)
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError('Frozen Git source mismatch')
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = {g: {k: [worlds.EvidenceWorld(**w) for w in v] for k, v in cases.items()}
                for g, cases in json.load(f).items()}
    validate(meta, data)
    rebuilt = pairs.make_data(meta['config'])
    validate(meta, rebuilt)
    negative = {}
    probe = deepcopy(data)
    group = next(iter(probe))
    probe[group]['base'][0].events[0][1] = (probe[group]['base'][0].events[0][1] + 1) % 3
    for name, bad_meta, bad_data in [('actual_event', meta, probe),
                                   ('missing_group', meta, {k: v for k, v in data.items() if k != group})]:
        try:
            validate(bad_meta, bad_data)
        except ValueError:
            negative[name] = True
        else:
            raise ValueError('Negative integrity check did not fail')
    bad_meta = deepcopy(meta)
    bad_meta['source_sha256']['paired_run.py'] = '0' * 64
    try:
        validate_sources(bad_meta)
    except ValueError:
        negative['source_hash'] = True
    else:
        raise ValueError('Source mutation accepted')
    archive = run.ROOT / 'artifacts/evidence-v1/checkpoints.tar.gz'
    if run.digest(archive) != meta['config']['checkpoint_archive_sha256']:
        raise ValueError('Checkpoint archive changed')
    with gzip.open(args.run / 'results.json.gz', 'rt') as f:
        rows = json.load(f)
    if [r['seed'] for r in rows] != meta['config']['seeds']:
        raise ValueError('Seed set mismatch')
    cached = {g: {k: worlds.cache(v, meta['config']['batch_size']) for k, v in cases.items()} for g, cases in data.items()}
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    checks, outputs = 0, 0
    for row, (seed, model) in zip(rows, run.load_models(archive, meta['config']['seeds']).items()):
        if set(row['predictions']) != set(run.MODES) or set(row['scores']) != set(run.MODES):
            raise ValueError('Incomplete probe modes')
        for mode in run.MODES:
            for group, cases in data.items():
                predictions = {k: predict(run.Probe(model, mode), cached[group][k]) for k in cases}
                if predictions != row['predictions'][mode][group]:
                    raise ValueError('Full node output replay mismatch')
                scores = {k: run.measurements(cases['base'], v, predictions['base'], predictions[k]) for k, v in cases.items()}
                if scores != row['scores'][mode][group]:
                    raise ValueError('Score replay mismatch')
                checks += len(cases)
                outputs += sum(len(v) * 3 * v[0].n for v in cases.values())
            print(json.dumps({'replayed': True, 'seed': seed, 'mode': mode}), flush=True)
    summary = run.summarize(rows)
    if summary != json.loads((args.run / 'summary.json').read_text()):
        raise ValueError('Summary mismatch')
    if run.gates(summary, meta['config']['gates']) != json.loads((args.run / 'gates.json').read_text()):
        raise ValueError('Gate mismatch')
    write(args.run / 'verification.json', {'replayed_groups': checks, 'scalar_node_outputs': outputs,
        'independent_forward_backward_truth': True, 'pair_truth_identical_all_nodes': True,
        'deterministic_data_regeneration': True, 'frozen_git_sources': True,
        'integrity_negative_controls': negative, 'prediction_and_score_replay': True})


if __name__ == '__main__':
    main()
