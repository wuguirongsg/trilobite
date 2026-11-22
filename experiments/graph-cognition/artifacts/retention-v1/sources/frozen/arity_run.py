"""J6 2x2 factorial retraining; hidden worlds constructed only in confirm."""

import argparse
from copy import deepcopy
import gzip
import json
from pathlib import Path
import platform
import random
import subprocess
import time

import numpy as np
import torch
from torch import nn

import evidence_worlds as worlds
from evidence_run import score, predict, write
from evidence_review import gates as evidence_gates
import paired_run as paired
import paired_worlds
import arity_worlds
from arity_models import ArityCircuit

ROOT = Path(__file__).resolve().parent
SOURCES = ('arity_worlds.py', 'arity_models.py', 'arity_run.py', 'arity_review.py', 'test_arity.py',
           'protocol-arity.json', 'evidence_worlds.py', 'evidence_run.py', 'evidence_models.py',
           'evidence_review.py', 'paired_worlds.py', 'paired_run.py')
GROUPS = ('iid2', 'seen3', 'novel', 'deep', 'arity4', 'arity5', 'combined')
PAIRS = ('pair_iid', 'pair_novel', 'pair_deep')


def build(variant):
    return ArityCircuit(variant.split('_')[0])


def fit(variant, seed, config, data, cached, output):
    torch.manual_seed(seed)
    model = build(variant)
    coverage = variant.split('_')[1]
    train, dev = 'train_' + coverage, 'dev_' + coverage
    optimizer = torch.optim.Adam(model.parameters(), lr=config['learning_rate'], weight_decay=config['weight_decay'])
    rng = random.Random(seed)
    state, best, history = deepcopy(model.state_dict()), -1., []
    start = time.perf_counter()
    for epoch in range(1, config['epochs'] + 1):
        model.train()
        order = list(range(len(cached[train]))); rng.shuffle(order)
        total = 0.
        for i in order:
            inputs, labels, memory, target = cached[train][i][(epoch + i) % 3]
            logits = model(inputs)
            row = torch.arange(len(labels))
            loss = .5 * (nn.functional.cross_entropy(logits[row, memory], labels[row, memory]) +
                         nn.functional.cross_entropy(logits[row, target], labels[row, target]))
            loss += config['auxiliary_weight'] * nn.functional.cross_entropy(logits.reshape(-1, 4), labels.reshape(-1))
            optimizer.zero_grad(); loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1); optimizer.step()
            total += float(loss.detach()) * len(labels)
        validation = score(model, cached[dev], data[dev])
        selection = min(validation['memory']['f1'], validation['target']['f1'], validation['six_correct'],
                        validation['withdraw_changed_accuracy'], validation['redundant_accuracy'])
        history.append({'epoch': epoch, 'loss': total / len(data[train]), 'selection': selection,
                        'dev_target_f1': validation['target']['f1'], 'dev_six': validation['six_correct']})
        if selection > best:
            state, best = deepcopy(model.state_dict()), selection
        if epoch == 1 or epoch % 10 == 0:
            print(json.dumps({'variant': variant, 'seed': seed, **history[-1],
                              'elapsed': round(time.perf_counter() - start, 1)}), flush=True)
    model.load_state_dict(state)
    torch.save({'variant': variant, 'seed': seed, 'config': config, 'state': state}, output / f'{variant}-{seed}.pt')
    return model, {'history': history, 'best_selection': best, 'seconds': time.perf_counter() - start,
                   'parameters': sum(p.numel() for p in model.parameters())}


def evaluate_pairs(model, cached, data):
    scores, predictions = {}, {}
    for group in PAIRS:
        cases = {k: data[group + '/' + k] for k in paired_worlds.TRANSFORMS}
        pred = {k: predict(model, cached[group + '/' + k]) for k in cases}
        predictions[group] = pred
        scores[group] = {k: paired.measurements(cases['base'], v, pred['base'], pred[k]) for k, v in cases.items()}
    return scores, predictions


def summarize(rows, config):
    basic, invariant = {}, {}
    for variant in config['variants']:
        basic[variant], invariant[variant] = {}, {}
        for group in GROUPS:
            basic[variant][group] = {}
            for key in ('memory_f1', 'target_f1', 'six_correct', 'withdraw_changed_accuracy', 'restore_accuracy',
                        'redundant_accuracy', 'conflict_recall', 'unknown_false_definite'):
                entries = [r['models'][variant]['test'][group] for r in rows]
                values = [e[key.split('_')[0]]['f1'] if key.endswith('_f1') else e[key] for e in entries]
                basic[variant][group][key] = None if values[0] is None else {
                    'mean': float(np.mean(values)), 'per_seed': values, 'min': min(values), 'max': max(values)}
        for group in PAIRS:
            invariant[variant][group] = {}
            for kind in paired_worlds.TRANSFORMS:
                stats = {}
                for key in ('memory_f1', 'target_f1', 'six_correct', 'pair_six_correct', 'target_triplet_correct',
                            'flip_rate', 'spoiled_given_base_correct', 'conflict_recall', 'unknown_false_support'):
                    values = [r['models'][variant]['pairs'][group][kind][key] for r in rows]
                    stats[key] = None if values[0] is None else {
                        'mean': float(np.mean(values)), 'per_seed': values, 'min': min(values), 'max': max(values)}
                invariant[variant][group][kind] = stats
    return {'basic': basic, 'paired': invariant}


def gates(summary, config):
    basic = evidence_gates(summary['basic'], config['basic_gates'])
    invariant = paired.gates(summary['paired'], config['pair_gates'])
    return {v: {'basic': basic[v], 'paired': invariant[v],
                'passes': basic[v]['passes'] and invariant[v]['passes']} for v in config['variants']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--phase', choices=['development', 'confirm'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.output.is_absolute():
        parser.error('Absolute output required')
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    config = json.loads((ROOT / 'protocol-arity.json').read_text())
    seeds = [0] if args.phase == 'development' else config['seeds']
    data = arity_worlds.data(config, args.phase == 'confirm')
    meta = {'phase': args.phase, 'config': config, 'seeds_executed': seeds,
        'git_head': subprocess.check_output(['rtk', 'proxy', 'git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'source_sha256': {n: paired.digest(ROOT / n) for n in SOURCES},
        'data_sha256': {k: worlds.fingerprint(v) for k, v in data.items()},
        'python': platform.python_version(), 'torch': torch.__version__, 'numpy': np.__version__}
    write(args.output / 'metadata.json', meta)
    with gzip.open(args.output / 'data.json.gz', 'wt') as f:
        json.dump({k: [v.to_dict() for v in values] for k, values in data.items()}, f)
    cached = {k: worlds.cache(v, config['batch_size']) for k, v in data.items()}
    rows = []
    for seed in seeds:
        row = {'seed': seed, 'models': {}}
        for variant in config['variants']:
            model, detail = fit(variant, seed, config, data, cached, args.output)
            if args.phase == 'confirm':
                detail['test'] = {g: score(model, cached[g], data[g]) for g in GROUPS}
                detail['pairs'], detail['pair_predictions'] = evaluate_pairs(model, cached, data)
                detail['interventions'] = {k: score(model, cached['iid2'], data['iid2'], k)
                                           for k in ('no_messages', 'untyped', 'untyped_gates')}
            row['models'][variant] = detail
            write(args.output / f'seed-{seed}-partial.json', row)
        rows.append(row)
        with gzip.open(args.output / 'results.json.gz', 'wt') as f:
            json.dump(rows, f)
    if args.phase == 'confirm':
        summary = summarize(rows, config)
        write(args.output / 'summary.json', summary)
        write(args.output / 'gates.json', gates(summary, config))


if __name__ == '__main__':
    main()
