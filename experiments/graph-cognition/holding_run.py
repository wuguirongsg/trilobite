"""J3 factorial: explicit event writes versus clock updates, short/wide training."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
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

import joint_worlds as base
import holding_worlds as worlds
from holding_models import HoldingGraph
from joint_run import score, predict, write
from revision_run import paired_score, summarize as prior_summary

ROOT = Path(__file__).resolve().parent
VARIANTS = ['clock_short', 'clock_wide', 'event_short', 'event_wide']
SOURCES = ('holding_models.py', 'holding_worlds.py', 'holding_run.py', 'holding_evidence.py',
           'protocol-holding.json', 'test_holding.py', 'joint_models.py', 'joint_worlds.py',
           'joint_run.py', 'worlds.py', 'revision_models.py', 'revision_run.py',
           'joint_evidence.py', 'revision_evidence.py')


def emit(output, value):
    line = json.dumps(value)
    print(line, flush=True)
    with (output / 'run.log').open('a') as f:
        f.write(line + '\n')


def build(variant):
    return HoldingGraph(event_driven=variant.startswith('event_'))


def prepare(config, confirm):
    return worlds.make_data(config, confirm)


def evaluate(model, cached, data, group):
    result = paired_score(model, cached[group], cached[group + '_after'], data[group], data[group + '_after'],
                          cached[group + '_twice'], data[group + '_twice'])
    held = score(model, cached[group + '_hold'], data[group + '_hold'])
    result['after_hold'] = held
    result['hold_disagreement'] = float(np.mean([a != b for a, b in zip(result['predictions'], held['predictions'])]))
    return result


def fit(variant, seed, config, cached, data, output):
    torch.manual_seed(seed)
    model = build(variant)
    optimizer = torch.optim.Adam(model.parameters(), lr=config['learning_rate'], weight_decay=config['weight_decay'])
    rng = random.Random(seed)
    length = 'wide' if variant.endswith('_wide') else 'short'
    train_key = 'train_' + length
    best, state, history = -1., deepcopy(model.state_dict()), []
    start = time.perf_counter()
    for epoch in range(1, config['epochs'] + 1):
        model.train()
        order = list(range(len(cached[train_key])))
        rng.shuffle(order)
        total = 0
        for i in order:
            key = train_key + ('_after' if (i // 4 + epoch) % 2 == 0 else '')
            inputs, _, labels = cached[key][i]
            optimizer.zero_grad()
            logits = model(inputs)
            loss = nn.functional.cross_entropy(logits.reshape(-1, 4), labels.reshape(-1))
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1)
            optimizer.step()
            total += float(loss.detach()) * len(labels)
        values = []
        fours = []
        for k in ['dev_short', 'dev_wide']:
            v = paired_score(model, cached[k], cached[k + '_after'], data[k], data[k + '_after'])
            values.extend([v['memory']['macro_f1'], v['reasoning']['macro_f1'],
                           v['after_revision']['memory']['accuracy'], v['after_revision']['reasoning']['accuracy'],
                           v['first_fact_after_both']])
            fours.append(v['revision_four_correct'])
        selection = min(values)
        entry = {'epoch': epoch, 'loss': total / len(data[train_key]), 'selection': selection,
                 'dev_short_four': fours[0], 'dev_wide_four': fours[1]}
        history.append(entry)
        if selection > best:
            best, state = selection, deepcopy(model.state_dict())
        if epoch == 1 or epoch % 10 == 0 or epoch == config['epochs']:
            emit(output, {'variant': variant, 'seed': seed, **entry, 'elapsed': round(time.perf_counter() - start, 2)})
    model.load_state_dict(state)
    torch.save({'variant': variant, 'seed': seed, 'config': config, 'state': state}, output / f'{variant}-{seed}.pt')
    return model, {'history': history, 'best_selection': best, 'seconds': time.perf_counter() - start,
                   'parameters': sum(p.numel() for p in model.parameters())}


def summarize(rows, groups):
    result = prior_summary(rows, {'variants': VARIANTS}, groups)
    for variant in VARIANTS:
        for g in groups:
            vals = [r['models'][variant]['test'][g]['hold_disagreement'] for r in rows]
            result[variant][g]['hold_disagreement'] = {'mean': float(np.mean(vals)),
                'std': float(np.std(vals, ddof=1)), 'per_seed': vals}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--phase', choices=['development', 'confirm'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.output.is_absolute():
        parser.error('Output must be absolute')
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    config = json.loads((ROOT / 'protocol-holding.json').read_text())
    if args.phase == 'development':
        config['seeds'] = [0]
    data, groups = prepare(config, args.phase == 'confirm')
    meta = {'phase': args.phase, 'config': config, 'created_utc': datetime.now(timezone.utc).isoformat(),
            'python': platform.python_version(), 'torch': torch.__version__, 'numpy': np.__version__,
            'git_head': subprocess.check_output(['rtk', 'proxy', 'git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
            'source_sha256': {n: hashlib.sha256((ROOT / n).read_bytes()).hexdigest() for n in SOURCES},
            'data_sha256': {k: base.fingerprint(v) for k, v in data.items()}, 'test_groups': groups}
    write(args.output / 'metadata.json', meta)
    with gzip.open(args.output / 'data.json.gz', 'wt') as f:
        json.dump({k: [w.to_dict() for w in v] for k, v in data.items()}, f)
    cached = {k: worlds.cache(v, config['batch_size']) for k, v in data.items()}
    rows = []
    for seed in config['seeds']:
        row = {'seed': seed, 'models': {}}
        for variant in VARIANTS:
            model, details = fit(variant, seed, config, cached, data, args.output)
            details['test'] = {g: evaluate(model, cached, data, g) for g in groups}
            if groups:
                modes = ['no_messages', 'reset_each_tick', 'untyped'] + (['clocked'] if variant.startswith('event_') else [])
                details['interventions'] = {m: score(model, cached['iid'], data['iid'], intervention=m) for m in modes}
                renamed = [worlds.renamed(w, 4000000 + i) for i, w in enumerate(data['iid'])]
                pred = predict(model, worlds.cache(renamed, config['batch_size']))
                details['rename_disagreements'] = sum(a != b for a, b in zip(pred, details['test']['iid']['predictions']))
            row['models'][variant] = details
            write(args.output / f'seed-{seed}-partial.json', row)
        rows.append(row)
        write(args.output / 'results.json', rows)
    write(args.output / 'summary.json', summarize(rows, groups) if groups else {})
    emit(args.output, {'complete': True, 'phase': args.phase})


if __name__ == '__main__':
    main()
