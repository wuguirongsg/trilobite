"""E3b: factorial retention pilot, no hidden-test selection."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import time

import numpy as np
import torch

import attention_run as j7
import evidence_worlds as worlds
from evidence_run import score, write
import retention_worlds as tasks
from continual_models import ContinualCircuit
from retention_memory import FeedbackMemory
from continual_memory import stream
from retention_train import anchors, optimizer_for, train_chunk, learning_state
from continual_reference import RuleReference
from paired_run import digest

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'artifacts' / 'attention-v1'
STAGES = ('A', 'B', 'C', 'A2')
PREDICATES = (2, 3, 4, 2)
import continual_run as previous

SOURCES = tuple(dict.fromkeys(previous.SOURCES + ('retention_worlds.py', 'retention_memory.py',
    'retention_train.py', 'retention_run.py', 'retention_review.py', 'retention_analyze.py',
    'test_retention.py', 'protocol-retention.json')))


def validate_sources(meta):
    for name, value in meta['source_sha256'].items():
        if digest(ROOT / name) != value:
            raise ValueError('Source hash mismatch: ' + name)
        blob = subprocess.check_output(['rtk', 'proxy', 'git', 'show',
            meta['git_head'] + ':experiments/graph-cognition/' + name], cwd=ROOT)
        if hashlib.sha256(blob).hexdigest() != value:
            raise ValueError('Frozen source mismatch: ' + name)
    for name, value in meta['base_sha256'].items():
        if digest(BASE / name) != value:
            raise ValueError('Base artifact changed: ' + name)


def load_base(config, seed):
    path = BASE / f'softmax_mixed-{seed}.pt'
    if digest(path) != config['base_checkpoints'][str(seed)]:
        raise ValueError('Pretrained checkpoint identity mismatch')
    checkpoint = torch.load(path, weights_only=True)
    if checkpoint['variant'] != 'softmax_mixed' or checkpoint['seed'] != seed:
        raise ValueError('Wrong pretrained model')
    return checkpoint['state']


def load_old(confirm):
    path = BASE / ('data.json.gz' if confirm else 'development/data.json.gz')
    with gzip.open(path, 'rt') as f:
        return {k: [worlds.EvidenceWorld(**v) for v in values] for k, values in json.load(f).items()}


def table_for(group, config):
    original, corrected = tasks.rules(config['rule_seed'])
    return corrected if group.endswith('/A2') or group.startswith('corrected_cross/') else original


def diagnostic_coverage(data, config):
    counts = {}
    for group, values in data.items():
        if group.startswith(('train/', 'dev/')):
            continue
        tables = table_for(group, config); count = 0
        for world in values:
            tick = world.query_times[0]; truth = world.labels[0][world.target]
            active = {r for _, _, r in world.edges if r >= 2}
            affected = []
            for predicate in active:
                altered = dict(tables); altered[predicate] = tables[0]
                affected.append(tasks.oracle(world, tick, altered)[world.target] != truth)
            count += bool(affected) and all(affected)
        part = group.split('/')[0]
        minimum = config['diagnostic_worlds_min']['cross' if 'cross' in part else part]
        if count < minimum:
            raise ValueError('Insufficient independent diagnostic worlds: ' + group)
        counts[group] = {'joint_sensitive_initial_worlds': count, 'minimum': minimum}
    return counts


def sensitive(examples, predictions, tables):
    any_values, joint_values, counts = [], [], []
    for world, pred in zip(examples, predictions):
        active = sorted({r for _, _, r in world.edges if r >= 2})
        for phase, tick in enumerate(world.query_times):
            truth = world.labels[phase][world.target]
            changed = []
            for predicate in active:
                altered = dict(tables); altered[predicate] = tables[0]
                changed.append(tasks.oracle(world, tick, altered)[world.target] != truth)
            correct = pred[phase][world.target] == truth
            if any(changed):
                any_values.append(correct)
            if changed and all(changed):
                joint_values.append(correct)
            counts.append(sum(changed))
    mean = lambda x: float(np.mean(x)) if x else None
    return {'sensitive_accuracy': mean(any_values), 'sensitive_queries': len(any_values),
            'joint_sensitive_accuracy': mean(joint_values), 'joint_sensitive_queries': len(joint_values),
            'total_queries': len(counts)}


def new_score(model, cached, examples, tables):
    result = score(model, cached, examples)
    result.update(sensitive(examples, result['predictions'], tables))
    return result


def groups_at(stage, confirm):
    a = 'A2' if stage == 4 else 'A'
    if not confirm:
        return ['dev/' + k for k in (a, 'B', 'C')]
    groups = [part + '/' + k for part in ('test', 'long') for k in (a, 'B', 'C')]
    if stage == 3:
        groups += ['test/A2', 'long/A2']
    if stage >= 3:
        groups += [('corrected_cross/' if stage == 4 else 'cross/') + k for k in ('AB', 'BC', 'CA')]
    return groups


def evaluate(model, cached, data, old_cached, old, stage, config, confirm):
    result = {'new': {g: new_score(model, cached[g], data[g], table_for(g, config))
                      for g in groups_at(stage, confirm)}, 'old': {}}
    for group in (('iid2', 'combined') if confirm else ('dev_mixed',)):
        result['old'][group] = score(model, old_cached[group], old[group])
    return result


def final_old(model, cached, data):
    pairs, predictions = j7.evaluate_pairs(model, cached, data)
    return {'test': {g: score(model, cached[g], data[g]) for g in j7.GROUPS},
            'pairs': pairs, 'pair_predictions': predictions}


def run_model(mode, seed, config, data, cached, old, old_cached, output, confirm):
    torch.manual_seed(seed)
    model = ContinualCircuit(load_base(config, seed), seed)
    memory = FeedbackMemory(config['memory_quota'], config['memory_bytes'], config['memory_seed'] + seed)
    for item in anchors(old['train_mixed'], config['anchor_seed']):
        memory.add(item)
    reference = RuleReference()
    checkpoints, stages = {}, []
    initial = evaluate(model, cached, data, old_cached, old, 0, config, confirm)
    torch.save({'model': model.clone_state(), 'mode': mode, 'seed': seed, 'stage': 0, 'config': config},
               output / f'{mode}-{seed}-stage0.pt')
    checkpoints['0'] = initial
    start = time.perf_counter()
    for number, (name, predicate) in enumerate(zip(STAGES, PREDICATES), 1):
        family, version = ('A', 2) if name == 'A2' else (name, 1)
        invalidated = memory.invalidate(family, version) if name == 'A2' else 0
        if name == 'A2':
            reference.correct(predicate)
        optimizer = optimizer_for(model, mode, config, predicate)
        examples = stream(data['train/' + name], family, version, config['order_seed'] + number)
        history, curve = [], []
        dev = 'dev/' + name
        curve.append({'feedback_queries': 0, 'score': new_score(model, cached[dev], data[dev], table_for(dev, config))})
        for offset in range(0, len(examples), config['batch_size']):
            current = examples[offset:offset + config['batch_size']]
            if offset in config['resume_offsets']:
                torch.save(learning_state(model, optimizer, memory, number, offset),
                           output / f'{mode}-{seed}-stage{number}-offset{offset}-before.pt')
            record = train_chunk(model, optimizer, mode, current, memory, config)
            for item in current:
                reference.observe(item, predicate)
            record['offset'] = offset; history.append(record)
            if offset in config['resume_offsets']:
                torch.save(learning_state(model, optimizer, memory, number, offset + len(current)),
                           output / f'{mode}-{seed}-stage{number}-offset{offset}-after.pt')
            processed = offset + len(current)
            if processed in config['curve_queries']:
                curve.append({'feedback_queries': processed,
                              'score': new_score(model, cached[dev], data[dev], table_for(dev, config))})
        state = learning_state(model, optimizer, memory, number, len(examples))
        state.update(mode=mode, seed=seed, config=config)
        torch.save(state, output / f'{mode}-{seed}-stage{number}.pt')
        result = evaluate(model, cached, data, old_cached, old, number, config, confirm)
        checkpoints[str(number)] = result
        ref_groups = [g for g in groups_at(number, confirm)
                      if (g.split('/')[-1] in STAGES[:number] or
                          (g.startswith(('cross/', 'corrected_cross/')) and number >= 3))]
        if number == 4:
            ref_groups = groups_at(number, confirm)
        stages.append({'name': name, 'predicate': predicate, 'version': version,
            'invalidated_feedback': invalidated, 'feedback_queries': len(examples),
            'trainable_parameters': sum(p.numel() for p in model.parameters() if p.requires_grad),
            'trace': history, 'curve': curve,
            'reference': {g: reference.score(data[g]) for g in ref_groups},
            'reference_identified_after': dict(reference.identified_after),
            'memory_count': sum(map(len, memory.buckets.values())), 'memory_bytes': memory.size_bytes()})
        print(json.dumps({'mode': mode, 'seed': seed, 'stage': name,
            'dev_f1': curve[-1]['score']['target']['f1'],
            'dev_sensitive': curve[-1]['score']['sensitive_accuracy'],
            'seconds': round(time.perf_counter() - start, 1)}), flush=True)
    result = {'checkpoints': checkpoints, 'stages': stages,
              'total_parameters': sum(p.numel() for p in model.parameters()),
              'seconds': time.perf_counter() - start}
    if confirm:
        result['final_old'] = final_old(model, old_cached, old)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--phase', choices=['development', 'confirm'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.output.is_absolute():
        parser.error('Absolute unused output required')
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    config = json.loads((ROOT / 'protocol-retention.json').read_text())
    confirm = args.phase == 'confirm'
    seeds = config['seeds'] if confirm else [0]
    base_files = [f'softmax_mixed-{s}.pt' for s in config['seeds']] + [
        'data.json.gz', 'development/data.json.gz', 'metadata.json', 'gates.json']
    meta = {'phase': args.phase, 'config': config, 'seeds_executed': seeds,
        'git_head': subprocess.check_output(['rtk', 'proxy', 'git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'source_sha256': {n: digest(ROOT / n) for n in SOURCES},
        'base_sha256': {n: digest(BASE / n) for n in base_files}}
    validate_sources(meta)
    data = tasks.data(config, confirm)
    meta['data_sha256'] = {g: worlds.fingerprint(values) for g, values in data.items()}
    if confirm:
        write(args.output / 'coverage.json', diagnostic_coverage(data, config))
    write(args.output / 'metadata.json', meta)
    with gzip.open(args.output / 'data.json.gz', 'wt') as f:
        json.dump({g: [w.to_dict() for w in values] for g, values in data.items()}, f)
    old = load_old(confirm)
    cached = {g: worlds.cache(values, config['eval_batch_size']) for g, values in data.items()
              if not g.startswith('train/')}
    old_cached = {g: worlds.cache(values, config['eval_batch_size']) for g, values in old.items()
                  if not g.startswith('train_')}
    rows = []
    for seed in seeds:
        row = {'seed': seed, 'models': {}}
        for mode in config['modes']:
            row['models'][mode] = run_model(mode, seed, config, data, cached, old,
                                            old_cached, args.output, confirm)
            with gzip.open(args.output / f'seed-{seed}-partial.json.gz', 'wt') as f:
                json.dump(row, f)
        rows.append(row)
        with gzip.open(args.output / 'results.json.gz', 'wt') as f:
            json.dump(rows, f)
    if confirm:
        from continual_evaluate import summarize, gates
        summary = summarize(rows, data, config)
        write(args.output / 'summary.json', summary)
        write(args.output / 'gates.json', gates(summary, config))


if __name__ == '__main__':
    main()
