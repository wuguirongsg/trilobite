"""J7 independent truth, freeze identity, development identity and full replay."""

import argparse
from copy import deepcopy
import gzip
import json
from pathlib import Path
import random

import torch

import attention_run as run
import attention_worlds
import evidence_worlds as worlds
from arity_review import truth_check
from evidence_review import validate_data
from evidence_run import score, predict, write
from paired_worlds import TRANSFORMS


def permutation_check(model, examples):
    rng = random.Random(7100201)
    changed, permutations = [], []
    for w in examples:
        ids = list(range(w.n)); rng.shuffle(ids)
        changed.append(worlds.renamed(w, ids, rng)); permutations.append(ids)
    before = predict(model, worlds.cache(examples, len(examples)))
    after = predict(model, worlds.cache(changed, len(changed)))
    for a, b, ids in zip(before, after, permutations):
        if any([b[k][j] for j in ids] != a[k] for k in range(3)):
            raise ValueError('Node/edge permutation changed outputs')
    return len(examples) * 3 * examples[0].n


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--development', type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute() or not args.development.is_absolute():
        parser.error('Absolute paths required')
    meta = json.loads((args.run / 'metadata.json').read_text())
    if meta['phase'] != 'confirm':
        raise ValueError('Confirmation required')
    cfg = meta['config']; run.validate_sources(meta)
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = {k: [worlds.EvidenceWorld(**v) for v in values] for k, values in json.load(f).items()}
    validate_data(meta, data); truth_check(data)
    validate_data(meta, attention_worlds.data(cfg, True))
    negative = {}
    for kind in ('actual_event', 'missing_key', 'source'):
        try:
            if kind == 'source':
                bad = deepcopy(meta); bad['source_sha256']['attention_models.py'] = '0' * 64
                run.validate_sources(bad, False)
            elif kind == 'missing_key':
                bad = dict(data); del bad['train_mixed']; validate_data(meta, bad)
            else:
                bad = deepcopy(data)
                bad['train_mixed'][0].events[0][1] = (bad['train_mixed'][0].events[0][1] + 1) % 3
                validate_data(meta, bad)
        except ValueError:
            negative[kind] = True
        else:
            raise ValueError('Tampered archive was accepted')
    dev_meta = json.loads((args.development / 'metadata.json').read_text())
    if (dev_meta['phase'] != 'development' or dev_meta['config'] != cfg or
            dev_meta['source_sha256'] != meta['source_sha256']):
        raise ValueError('Development identity changed')
    if set(dev_meta['data_sha256']) != {'train_mixed', 'dev_mixed'}:
        raise ValueError('Development constructed hidden data')
    if any(dev_meta['data_sha256'][k] != meta['data_sha256'][k] for k in dev_meta['data_sha256']):
        raise ValueError('Development data mismatch')
    with gzip.open(args.run / 'results.json.gz', 'rt') as f:
        rows = json.load(f)
    if [r['seed'] for r in rows] != cfg['seeds'] or meta['seeds_executed'] != cfg['seeds']:
        raise ValueError('Incomplete seed set')
    cached = {k: worlds.cache(v, cfg['batch_size']) for k, v in data.items()
              if not k.startswith(('train_', 'dev_'))}
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    checks, count, dev_equal, equivariant = 0, 0, {}, {}
    for row in rows:
        if set(row['models']) != set(cfg['variants']):
            raise ValueError('Incomplete conditions')
        for variant, detail in row['models'].items():
            checkpoint = torch.load(args.run / f"{variant}-{row['seed']}.pt", weights_only=True)
            if (checkpoint['seed'], checkpoint['variant'], checkpoint['config']) != (row['seed'], variant, cfg):
                raise ValueError('Checkpoint identity mismatch')
            model = run.build(variant); model.load_state_dict(checkpoint['state'])
            if detail['parameters'] != sum(p.numel() for p in model.parameters()):
                raise ValueError('Parameter count mismatch')
            if row['seed'] == 0:
                dev = torch.load(args.development / f'{variant}-0.pt', weights_only=True)
                dev_equal[variant] = all(torch.equal(v, dev['state'][k]) for k, v in checkpoint['state'].items())
                if not dev_equal[variant]:
                    raise ValueError('Seed0 development mismatch')
            for group in run.GROUPS:
                if score(model, cached[group], data[group]) != detail['test'][group]:
                    raise ValueError('Basic replay mismatch')
                if not all(detail['test'][group]['subset_counts'].values()):
                    raise ValueError('Required scoring subset absent')
                checks += 1; count += len(data[group]) * 3 * data[group][0].n
            pairs, predictions = run.evaluate_pairs(model, cached, data)
            if pairs != detail['pairs'] or predictions != detail['pair_predictions']:
                raise ValueError('Pair replay mismatch')
            checks += len(run.PAIRS) * len(TRANSFORMS)
            count += sum(len(data[g + '/' + k]) * 3 * data[g + '/' + k][0].n
                         for g in run.PAIRS for k in TRANSFORMS)
            expected_modes = {'no_messages', 'untyped', 'untyped_gates'}
            if variant.startswith(('softmax', 'sigmoid')):
                expected_modes.add('uniform_attention')
            if set(detail['interventions']) != expected_modes:
                raise ValueError('Incomplete interventions')
            for mode, saved in detail['interventions'].items():
                if score(model, cached['iid2'], data['iid2'], mode) != saved:
                    raise ValueError('Intervention replay mismatch')
                checks += 1; count += len(data['iid2']) * 3 * data['iid2'][0].n
            equivariant[f"{variant}-{row['seed']}"] = permutation_check(model, data['iid2'][:16])
            print(json.dumps({'replayed': True, 'seed': row['seed'], 'variant': variant}), flush=True)
    summary = run.summarize(rows, cfg)
    if (summary != json.loads((args.run / 'summary.json').read_text()) or
            run.gates(summary, cfg) != json.loads((args.run / 'gates.json').read_text())):
        raise ValueError('Summary/gates mismatch')
    write(args.run / 'verification.json', {'checkpoint_count': len(rows) * len(cfg['variants']),
        'replayed_groups': checks, 'scalar_node_outputs': count,
        'permuted_node_outputs': sum(equivariant.values()), 'permutation_checks': equivariant,
        'independent_truth_and_pairs': True, 'frozen_git_sources': True,
        'deterministic_regeneration': True, 'seed0_development_equal': dev_equal,
        'integrity_negative_controls': negative})


if __name__ == '__main__':
    main()
