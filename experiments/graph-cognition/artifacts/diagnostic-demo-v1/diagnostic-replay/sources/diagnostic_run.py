"""Frozen E3b observation on new development probes, never optimizer training."""

import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess

import torch

import diagnostic_worlds as tasks
import evidence_worlds as worlds
from continual_models import ContinualCircuit

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'artifacts/retention-v1'
SOURCES = ('diagnostic_run.py', 'diagnostic_worlds.py', 'dependency_demo.py', 'test_diagnostic.py',
           'protocol-diagnostic.json', 'attention_models.py', 'arity_models.py', 'continual_models.py',
           'evidence_worlds.py', 'retention_worlds.py')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def validate_sources(metadata):
    for name, expected in metadata['source_sha256'].items():
        blob = subprocess.check_output(['rtk', 'proxy', 'git', 'show',
            metadata['git_head'] + ':experiments/graph-cognition/' + name], cwd=ROOT)
        if hashlib.sha256(blob).hexdigest() != expected or digest(ROOT / name) != expected:
            raise ValueError('Frozen source mismatch: ' + name)


def model_from(path, seed):
    state = torch.load(path, weights_only=True)['model']
    core = {k[5:]: v for k, v in state.items() if k.startswith('core.')}
    model = ContinualCircuit(core, seed); model.load_state_dict(state); model.eval()
    for p in model.parameters():
        p.requires_grad_(False)
    return model


def observe(model, inputs):
    frames, queries, keys = [], [], []
    handles = [model.core.readout.register_forward_hook(
        lambda _, args, value: frames.append((args[0].detach().clone(), value.detach().clone()))),
        model.core.query.register_forward_hook(lambda _, args, value: queries.append(value.detach().clone())),
        model.core.key.register_forward_hook(lambda _, args, value: keys.append((args[0].detach().clone(), value.detach().clone())))]
    try:
        with torch.no_grad():
            result = model(inputs)
    finally:
        for handle in handles:
            handle.remove()
    with torch.no_grad():
        if not torch.equal(result, model(inputs)):
            raise ValueError('Observation hooks changed predictions')
    return result, frames, queries, keys


def node_depths(world):
    parents = defaultdict(list)
    for a, b, _ in world.edges:
        parents[b].append(a)
    depths = {i: 0 for i, op in enumerate(world.ops) if op == 0}
    while len(depths) < world.n:
        before = len(depths)
        for node in range(world.n):
            if node not in depths and all(a in depths for a in parents[node]):
                if not parents[node]:
                    raise ValueError('Gate without parents')
                depths[node] = 1 + max(depths[a] for a in parents[node])
        if len(depths) == before:
            raise ValueError('Cycle in diagnostic graph')
    return depths


def attention_stats(model, inputs, q, key, message, target):
    bias = torch.cat((model.core.relation_bias, torch.stack(list(model.new_bias))))
    values = (q[inputs['dst']].reshape(-1, 2, 8) * key.reshape(-1, 2, 8)).sum(2) / math.sqrt(8)
    values += bias[inputs['rel']]
    mask = inputs['dst'] == target
    if not mask.any():
        return {'entropy': None, 'message_norm': None}
    weights = values[mask].softmax(0)
    return {'entropy': float(-(weights * weights.clamp_min(1e-12).log()).sum(0).mean()),
            'message_norm': float(message[mask].norm(dim=1).mean())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.output.is_absolute():
        parser.error('Absolute unused output required')
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    cfg = json.loads((ROOT / 'protocol-diagnostic.json').read_text())
    parent = json.loads((BASE / 'manifest.json').read_text())
    if digest(BASE / 'manifest.json') != cfg['parent_manifest_sha256']:
        raise ValueError('Parent manifest changed')
    for name, value in parent['files'].items():
        if digest(BASE / name) != value:
            raise ValueError('Parent archive changed: ' + name)
    meta = {'git_head': subprocess.check_output(['rtk', 'proxy', 'git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
            'config': cfg, 'source_sha256': {n: digest(ROOT / n) for n in SOURCES}, 'training': False}
    validate_sources(meta); write(args.output / 'metadata.json', meta)
    original, corrected = tasks.rules(cfg['rule_seed']); data = {}
    for i, pattern in enumerate(tasks.PATTERNS):
        for depth in cfg['depths']:
            group = f'{pattern}/depth{depth}'
            values = tasks.split(cfg['development_seed'] + i * 10 + depth, cfg['worlds_per_group'],
                                 [depth], tasks.PATTERNS[pattern], original, group,
                                 secondary_tables=corrected, pattern=pattern)
            for stage, tables in [(3, original), (4, corrected)]:
                data[f'{stage}/{group}'] = [tasks.relabel(w, tables) for w in values]
    for group, values in data.items():
        tables = original if group.startswith('3/') else corrected
        for w in values:
            for i, tick in enumerate(w.query_times):
                if tasks.reference(w, tick, tables) != w.labels[i]:
                    raise ValueError('Independent truth mismatch')
    with gzip.open(args.output / 'data.json.gz', 'wt') as f:
        json.dump({k: [w.to_dict() for w in v] for k, v in data.items()}, f)
    rows, summary = [], {}
    all_centroids = defaultdict(list)
    checkpoint_dir = args.output / 'checkpoints'; checkpoint_dir.mkdir()
    for seed in cfg['seeds']:
        for stage in (3, 4):
            name = f'relation_all-{seed}-stage{stage}.pt'; path = BASE / name
            before = digest(path); shutil.copyfile(path, checkpoint_dir / name)
            model = model_from(path, seed)
            initial = {k: v.clone() for k, v in model.state_dict().items()}
            for group, values in data.items():
                if not group.startswith(str(stage) + '/'):
                    continue
                counters = Counter(); witnesses = []; predicted = []; attention = []
                for phase in range(3):
                    inputs, _, _, _ = worlds.collate(values, phase)
                    output, frames, q, k = observe(model, inputs); pred = output.argmax(-1)
                    predicted.append(pred.tolist())
                    for row, w in enumerate(values):
                        truth = w.labels[phase]; p = pred[row].tolist(); counters['queries'] += 1
                        counters['truth_state_' + str(truth[w.target])] += 1
                        counters['correct_state_' + str(truth[w.target])] += int(p[w.target] == truth[w.target])
                        wrong = p[w.target] != truth[w.target]; counters['target_errors'] += wrong
                        ancestors = worlds.ancestors(w); depth = node_depths(w)
                        errors = [n for n in ancestors if p[n] != truth[n]]
                        if errors:
                            first = min(errors, key=lambda n: (depth[n], n))
                            counters['first_readout_difference_depth_' + str(depth[first])] += 1
                        if wrong:
                            if not [n for n in errors if n != w.target]:
                                counters['target_wrong_other_ancestor_readouts_correct'] += 1
                            if len(witnesses) < 2:
                                witnesses.append({'uid': w.uid, 'phase': phase, 'target': w.target,
                                    'truth': truth[w.target], 'prediction': p[w.target],
                                    'different_ancestors': errors, 'first_difference_depth': min(depth[n] for n in errors)})
                        tick = w.query_times[phase] - 1; offset = row * w.n
                        hs = frames[tick][0][offset:offset + w.n]
                        for node in ancestors:
                            all_centroids[f'{seed}/{group}/{truth[node]}/{w.ops[node]}'].append(hs[node].tolist())
                        stats = attention_stats(model, inputs, q[tick], k[tick][1], k[tick][0], offset + w.target)
                        attention.append({'wrong': wrong, **stats})
                key = f'{seed}/{group}'
                counters['worlds'] = len(values)
                counters['three_queries_all_correct'] = sum(all(
                    predicted[phase][row][world.target] == world.labels[phase][world.target]
                    for phase in range(3)) for row, world in enumerate(values))
                summary[key] = {**dict(counters), 'accuracy': 1 - counters['target_errors'] / counters['queries'],
                                'witnesses': witnesses, 'target_attention': attention}
                rows.append({'seed': seed, 'stage': stage, 'group': group, 'predictions': predicted})
            if digest(path) != before or any(not torch.equal(v, initial[k]) for k, v in model.state_dict().items()):
                raise ValueError('Frozen model changed')
            print(json.dumps({'seed': seed, 'stage': stage, 'groups': 12, 'unchanged_weights': True}), flush=True)
    with gzip.open(args.output / 'predictions.json.gz', 'wt') as f:
        json.dump(rows, f)
    centroids = {k: {'count': len(v), 'mean': torch.tensor(v).mean(0).tolist(),
                      'within_mean_squared_distance': float((torch.tensor(v) - torch.tensor(v).mean(0)).square().sum(1).mean())}
                 for k, v in all_centroids.items()}
    write(args.output / 'summary.json', summary); write(args.output / 'centroids.json', centroids)
    write(args.output / 'verification.json', {'independent_truth': True, 'all_observed_outputs_exact': True,
        'checkpoints_unchanged': 10, 'queries': sum(v['queries'] for v in summary.values()),
        'causal_mechanism': 'inconclusive; readouts/attention are diagnostic evidence, not proof'})
    for n in SOURCES:
        (args.output / 'sources').mkdir(exist_ok=True)
        shutil.copyfile(ROOT / n, args.output / 'sources' / n)
    write(args.output / 'manifest.json', {'files': {str(p.relative_to(args.output)): digest(p)
        for p in args.output.rglob('*') if p.is_file()}})


if __name__ == '__main__':
    main()
