"""J4: end-to-end learning of multi-premise evidence maintenance."""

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

import evidence_worlds as worlds
from evidence_models import EvidenceCircuit

ROOT = Path(__file__).resolve().parent
SOURCES = ('evidence_worlds.py', 'evidence_models.py', 'evidence_run.py', 'evidence_review.py',
           'protocol-evidence.json', 'test_evidence.py')


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def emit(output, value):
    line = json.dumps(value)
    print(line, flush=True)
    with (output / 'run.log').open('a') as f:
        f.write(line + '\n')


def build(variant):
    return EvidenceCircuit(cached=variant.startswith('cache_'), tombstones=variant.endswith('_forward'))


def metric(labels, predictions, classes):
    confusion = np.zeros((4, 4), dtype=int)
    for a, b in zip(labels, predictions):
        confusion[a, b] += 1
    f1 = []
    for c in classes:
        denominator = confusion[c].sum() + confusion[:, c].sum()
        f1.append(2 * confusion[c, c] / denominator if denominator else 0.)
    return {'f1': float(np.mean(f1)), 'accuracy': float(np.trace(confusion) / len(labels)),
            'confusion': confusion.tolist(), 'count': len(labels)}


def predict(model, cached, intervention='none'):
    model.eval()
    predictions = []
    with torch.no_grad():
        for phases in cached:
            all_phases = [model(inputs, intervention).argmax(2).tolist() for inputs, _, _, _ in phases]
            predictions.extend([[all_phases[k][i] for k in range(3)] for i in range(len(all_phases[0]))])
    return predictions


def score(model, cached, examples, intervention='none'):
    pred = predict(model, cached, intervention)
    memory_truth, memory_pred, target_truth, target_pred = [], [], [], []
    six = []
    changed, restored, redundant, conflicts, unknown = [], [], [], [], []
    failures = []
    for w, p in zip(examples, pred):
        mem = [w.labels[k][w.memory] for k in range(3)]
        target = [w.labels[k][w.target] for k in range(3)]
        got_mem = [p[k][w.memory] for k in range(3)]
        got_target = [p[k][w.target] for k in range(3)]
        memory_truth.extend(mem)
        memory_pred.extend(got_mem)
        target_truth.extend(target)
        target_pred.extend(got_target)
        ok = mem == got_mem and target == got_target
        six.append(ok)
        if target[0] != target[1]:
            changed.append(got_target[1] == target[1])
        if w.redundant and target[0] != 0:
            redundant.append(got_target[1] == target[1])
        restored.append(got_target[2] == target[2])
        conflicts.extend(g == y for g, y in zip(got_target, target) if y == 3)
        unknown.extend(g != 0 for g, y in zip(got_target, target) if y == 0)
        if not ok and len(failures) < 8:
            failures.append({'uid': w.uid, 'memory_truth': mem, 'memory_pred': got_mem,
                             'target_truth': target, 'target_pred': got_target})
    mean = lambda v: float(np.mean(v)) if v else None
    return {'memory': metric(memory_truth, memory_pred, [0, 1, 2]),
            'target': metric(target_truth, target_pred, [0, 1, 2, 3]),
            'six_correct': mean(six), 'withdraw_changed_accuracy': mean(changed),
            'restore_accuracy': mean(restored), 'redundant_accuracy': mean(redundant),
            'conflict_recall': mean(conflicts), 'unknown_false_definite': mean(unknown),
            'subset_counts': {'changed': len(changed), 'redundant_known': len(redundant),
                              'conflict_queries': len(conflicts), 'unknown_queries': len(unknown)},
            'predictions': pred, 'failures': failures}


def fit(variant, seed, config, cached, data, output):
    torch.manual_seed(seed)
    model = build(variant)
    optimizer = torch.optim.Adam(model.parameters(), lr=config['learning_rate'], weight_decay=config['weight_decay'])
    rng = random.Random(seed)
    state, best, history = deepcopy(model.state_dict()), -1., []
    start = time.perf_counter()
    for epoch in range(1, config['epochs'] + 1):
        model.train()
        order = list(range(len(cached['train'])))
        rng.shuffle(order)
        total = 0
        for i in order:
            inputs, labels, memory, target = cached['train'][i][(i + epoch) % 3]
            logits = model(inputs)
            row = torch.arange(len(labels))
            loss = .5 * (nn.functional.cross_entropy(logits[row, memory], labels[row, memory]) +
                         nn.functional.cross_entropy(logits[row, target], labels[row, target]))
            loss = loss + config['auxiliary_weight'] * nn.functional.cross_entropy(logits.reshape(-1, 4), labels.reshape(-1))
            optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1)
            optimizer.step()
            total += float(loss.detach()) * len(labels)
        result = score(model, cached['dev'], data['dev'])
        selection = min(result['memory']['f1'], result['target']['f1'], result['six_correct'],
                        result['withdraw_changed_accuracy'], result['redundant_accuracy'])
        entry = {'epoch': epoch, 'loss': total / len(data['train']), 'selection': selection,
                 'dev_target_f1': result['target']['f1'], 'dev_six': result['six_correct']}
        history.append(entry)
        if selection > best:
            best, state = selection, deepcopy(model.state_dict())
        if epoch == 1 or epoch % 10 == 0 or epoch == config['epochs']:
            emit(output, {'variant': variant, 'seed': seed, **entry, 'elapsed': round(time.perf_counter() - start, 2)})
    model.load_state_dict(state)
    torch.save({'variant': variant, 'seed': seed, 'config': config, 'state': state}, output / f'{variant}-{seed}.pt')
    return model, {'history': history, 'best_selection': best, 'seconds': time.perf_counter() - start,
                   'parameters': sum(p.numel() for p in model.parameters())}


def summarize(rows, config, groups):
    result = {}
    for variant in config['variants']:
        result[variant] = {}
        for group in groups:
            entries = [r['models'][variant]['test'][group] for r in rows]
            stats = {}
            for key in ['memory_f1', 'target_f1', 'six_correct', 'withdraw_changed_accuracy', 'restore_accuracy',
                        'redundant_accuracy', 'conflict_recall', 'unknown_false_definite']:
                values = [e[key.split('_')[0]]['f1'] if key.endswith('_f1') else e[key] for e in entries]
                if values[0] is None:
                    stats[key] = None
                else:
                    stats[key] = {'mean': float(np.mean(values)), 'std': float(np.std(values, ddof=1)), 'per_seed': values}
            result[variant][group] = stats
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
    config = json.loads((ROOT / 'protocol-evidence.json').read_text())
    if args.phase == 'development':
        config['seeds'] = [0]
    data = worlds.make_data(config, args.phase == 'confirm')
    groups = [k for k in data if k not in ['train', 'dev']]
    metadata = {'phase': args.phase, 'created_utc': datetime.now(timezone.utc).isoformat(), 'config': config,
        'python': platform.python_version(), 'torch': torch.__version__, 'numpy': np.__version__,
        'git_head': subprocess.check_output(['rtk', 'proxy', 'git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'source_sha256': {n: hashlib.sha256((ROOT / n).read_bytes()).hexdigest() for n in SOURCES},
        'data_sha256': {k: worlds.fingerprint(v) for k, v in data.items()}}
    write(args.output / 'metadata.json', metadata)
    with gzip.open(args.output / 'data.json.gz', 'wt') as f:
        json.dump({k: [w.to_dict() for w in v] for k, v in data.items()}, f)
    cached = {k: worlds.cache(v, config['batch_size']) for k, v in data.items()}
    rows = []
    for seed in config['seeds']:
        row = {'seed': seed, 'models': {}}
        for variant in config['variants']:
            model, detail = fit(variant, seed, config, cached, data, args.output)
            detail['test'] = {g: score(model, cached[g], data[g]) for g in groups}
            if groups:
                detail['interventions'] = {m: score(model, cached['iid'], data['iid'], m)
                                           for m in ['no_messages', 'untyped', 'untyped_gates']}
                renamed = [worlds.renamed(w, np.random.default_rng(5000000 + i).permutation(w.n).tolist())
                           for i, w in enumerate(data['iid'])]
                pred = predict(model, worlds.cache(renamed, config['batch_size']))
                old = detail['test']['iid']['predictions']
                detail['rename_query_disagreements'] = sum(
                    pred[i][k][v.memory] != old[i][k][w.memory] or pred[i][k][v.target] != old[i][k][w.target]
                    for i, (w, v) in enumerate(zip(data['iid'], renamed)) for k in range(3))
            row['models'][variant] = detail
            write(args.output / f'seed-{seed}-partial.json', row)
        rows.append(row)
        write(args.output / 'results.json', rows)
    write(args.output / 'summary.json', summarize(rows, config, groups) if groups else {})
    emit(args.output, {'complete': True, 'phase': args.phase})


if __name__ == '__main__':
    main()
