"""J7 fixed-budget retraining and fresh hidden confirmation."""

import argparse
from copy import deepcopy
import gzip
import hashlib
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
from evidence_run import score, write
from arity_run import GROUPS, PAIRS, evaluate_pairs, summarize, gates, SOURCES as OLD_SOURCES
import attention_worlds
from attention_models import build
from paired_run import digest

ROOT = Path(__file__).resolve().parent
SOURCES = tuple(dict.fromkeys(OLD_SOURCES + ('attention_models.py', 'attention_worlds.py',
    'attention_run.py', 'attention_review.py', 'attention_analyze.py', 'test_attention.py',
    'protocol-attention.json')))


def validate_sources(meta, git_objects=True):
    for name, expected in meta['source_sha256'].items():
        if digest(ROOT / name) != expected:
            raise ValueError('Source hash mismatch: ' + name)
        if git_objects:
            blob = subprocess.check_output(['rtk', 'proxy', 'git', 'show',
                meta['git_head'] + ':experiments/graph-cognition/' + name], cwd=ROOT)
            if hashlib.sha256(blob).hexdigest() != expected:
                raise ValueError('Frozen Git object mismatch: ' + name)


def fit(variant, seed, config, data, cached, output):
    torch.manual_seed(seed)
    model = build(variant)
    optimizer = torch.optim.Adam(model.parameters(), lr=config['learning_rate'],
                                 weight_decay=config['weight_decay'])
    rng = random.Random(seed)
    state, best, history = deepcopy(model.state_dict()), -1., []
    start = time.perf_counter()
    for epoch in range(1, config['epochs'] + 1):
        model.train()
        order = list(range(len(cached['train_mixed']))); rng.shuffle(order)
        total = 0.
        for i in order:
            inputs, labels, memory, target = cached['train_mixed'][i][(epoch + i) % 3]
            logits = model(inputs)
            row = torch.arange(len(labels))
            loss = .5 * (nn.functional.cross_entropy(logits[row, memory], labels[row, memory]) +
                         nn.functional.cross_entropy(logits[row, target], labels[row, target]))
            loss += config['auxiliary_weight'] * nn.functional.cross_entropy(
                logits.reshape(-1, 4), labels.reshape(-1))
            optimizer.zero_grad(); loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1); optimizer.step()
            total += float(loss.detach()) * len(labels)
        validation = score(model, cached['dev_mixed'], data['dev_mixed'])
        selection = min(validation['memory']['f1'], validation['target']['f1'], validation['six_correct'],
                        validation['withdraw_changed_accuracy'], validation['redundant_accuracy'])
        history.append({'epoch': epoch, 'loss': total / len(data['train_mixed']), 'selection': selection,
                        'dev_target_f1': validation['target']['f1'], 'dev_six': validation['six_correct']})
        if selection > best:
            state, best = deepcopy(model.state_dict()), selection
        if epoch == 1 or epoch % 10 == 0:
            print(json.dumps({'variant': variant, 'seed': seed, **history[-1],
                              'elapsed': round(time.perf_counter() - start, 1)}), flush=True)
    model.load_state_dict(state)
    torch.save({'variant': variant, 'seed': seed, 'config': config, 'state': state},
               output / f'{variant}-{seed}.pt')
    return model, {'history': history, 'best_selection': best, 'seconds': time.perf_counter() - start,
                   'parameters': sum(p.numel() for p in model.parameters())}


def benchmark(model, cached):
    # Report sequential CPU latency, not energy or matched FLOPs. Excludes collation.
    inputs = cached[0][2][0]
    model.eval()
    with torch.no_grad():
        model(inputs)
        samples = []
        for _ in range(5):
            start = time.perf_counter(); model(inputs)
            samples.append(time.perf_counter() - start)
    return {'median_batch_seconds': float(np.median(samples)), 'batch_worlds': inputs['batch'],
            'padded_ticks': inputs['events'].shape[1], 'repeats': 5}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--phase', choices=['development', 'confirm'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.output.is_absolute():
        parser.error('Absolute output required')
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    config = json.loads((ROOT / 'protocol-attention.json').read_text())
    seeds = [0] if args.phase == 'development' else config['seeds']
    meta = {'phase': args.phase, 'config': config, 'seeds_executed': seeds,
        'git_head': subprocess.check_output(['rtk', 'proxy', 'git', 'rev-parse', 'HEAD'],
                                           cwd=ROOT, text=True).strip(),
        'source_sha256': {n: digest(ROOT / n) for n in SOURCES},
        'python': platform.python_version(), 'torch': torch.__version__, 'numpy': np.__version__}
    validate_sources(meta)
    data = attention_worlds.data(config, args.phase == 'confirm')
    meta['data_sha256'] = {k: worlds.fingerprint(v) for k, v in data.items()}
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
                modes = ['no_messages', 'untyped', 'untyped_gates']
                if variant.startswith(('softmax', 'sigmoid')):
                    modes += ['uniform_attention']
                detail['interventions'] = {k: score(model, cached['iid2'], data['iid2'], k) for k in modes}
                detail['latency'] = benchmark(model, cached['iid2'])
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
