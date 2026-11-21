"""Posthoc E3a audit: preserve frozen scores; collect continuation failures without aborting.

Based on continual_review.py frozen at ed1e589a. This companion only changes
the fail-fast receipt for continuation; no model, data, training or gate edits.
"""

import argparse
from copy import deepcopy
import gzip
import json
from pathlib import Path

import torch

import continual_run as run
import continual_worlds as tasks
from continual_models import ContinualCircuit
from continual_memory import FeedbackMemory, case, key, stream
from continual_train import restore_learning, train_chunk, learning_state, tensor_tree_equal
from continual_evaluate import summarize, gates
from evidence_review import validate_data
import evidence_worlds as worlds
from evidence_run import write


def truth_check(data, config):
    for group, values in data.items():
        tables = run.table_for(group, config)
        for world in values:
            for phase, tick in enumerate(world.query_times):
                if world.labels[phase] != tasks.reference(world, tick, tables):
                    raise ValueError('Independent rule proof mismatch')
            if world.labels[0] != world.labels[2]:
                raise ValueError('Restoration truth mismatch')
    for part in ('test', 'long'):
        a, b = data[part + '/A'], data[part + '/A2']
        if any(x.edges != y.edges or x.events != y.events or x.uid != y.uid for x, y in zip(a, b)):
            raise ValueError('Correction comparison changed input facts')


def snapshot_count(result):
    return sum(len(v['predictions']) * 3 * len(v['predictions'][0][0])
               for section in ('new', 'old') for v in result[section].values())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--development', type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute() or not args.development.is_absolute():
        parser.error('Absolute paths required')
    meta = json.loads((args.run / 'metadata.json').read_text()); cfg = meta['config']
    if meta['phase'] != 'confirm':
        raise ValueError('Confirmation required')
    run.validate_sources(meta)
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = {k: [worlds.EvidenceWorld(**v) for v in values] for k, values in json.load(f).items()}
    validate_data(meta, data); truth_check(data, cfg)
    validate_data(meta, tasks.data(cfg, True))
    dev_meta = json.loads((args.development / 'metadata.json').read_text())
    expected = {part + '/' + stage for part in ('train', 'dev') for stage in run.STAGES}
    if (dev_meta['phase'] != 'development' or dev_meta['config'] != cfg or
            dev_meta['source_sha256'] != meta['source_sha256'] or set(dev_meta['data_sha256']) != expected or
            any(meta['data_sha256'][k] != dev_meta['data_sha256'][k] for k in expected)):
        raise ValueError('Development identity or data isolation mismatch')
    negative = {}
    for kind in ('feedback_event', 'missing_group', 'source'):
        try:
            if kind == 'source':
                bad = deepcopy(meta); bad['source_sha256']['continual_models.py'] = '0' * 64
                run.validate_sources(bad)
            elif kind == 'missing_group':
                bad = dict(data); del bad['train/A']; validate_data(meta, bad)
            else:
                bad = deepcopy(data); bad['train/A'][0].events[0][1] = 3; validate_data(meta, bad)
        except ValueError:
            negative[kind] = True
        else:
            raise ValueError('Integrity mutation accepted')
    with gzip.open(args.run / 'results.json.gz', 'rt') as f:
        rows = json.load(f)
    if [r['seed'] for r in rows] != cfg['seeds']:
        raise ValueError('Incomplete seeds')
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    old = run.load_old(True)
    old_cached = {g: worlds.cache(v, cfg['eval_batch_size']) for g, v in old.items()
                  if not g.startswith('train_')}
    cached = {g: worlds.cache(v, cfg['eval_batch_size']) for g, v in data.items() if not g.startswith('train/')}
    states, scalar_outputs, continuation, dev_equal, memory_max = 0, 0, {}, {}, 0
    for row in rows:
        if set(row['models']) != set(cfg['modes']):
            raise ValueError('Incomplete modes')
        for mode, detail in row['models'].items():
            base = run.load_base(cfg, row['seed'])
            model = ContinualCircuit(base, row['seed'])
            for stage in range(5):
                checkpoint = torch.load(args.run / f"{mode}-{row['seed']}-stage{stage}.pt", weights_only=True)
                if (checkpoint['mode'], checkpoint['seed'], checkpoint['stage'], checkpoint['config']) != (
                        mode, row['seed'], stage, cfg):
                    raise ValueError('Checkpoint identity mismatch')
                model.load_state_dict(checkpoint['model'])
                reproduced = run.evaluate(model, cached, data, old_cached, old, stage, cfg, True)
                if reproduced != detail['checkpoints'][str(stage)]:
                    raise ValueError('Stage prediction replay mismatch')
                states += 1; scalar_outputs += snapshot_count(reproduced)
                if row['seed'] == 0:
                    dev = torch.load(args.development / f'{mode}-0-stage{stage}.pt', weights_only=True)
                    equal = tensor_tree_equal(checkpoint['model'], dev['model'])
                    if stage:
                        equal &= tensor_tree_equal(checkpoint['optimizer'], dev['optimizer'])
                        equal &= tensor_tree_equal(checkpoint['memory'], dev['memory'])
                    dev_equal[f'{mode}/{stage}'] = bool(equal)
                    if not equal:
                        raise ValueError('Development learning state diverged')
                if stage:
                    memory = FeedbackMemory.restore(checkpoint['memory'])
                    memory_max = max(memory_max, memory.size_bytes())
                    if sum(map(len, memory.buckets.values())) > 4 * cfg['memory_quota'] or memory.size_bytes() > cfg['memory_bytes']:
                        raise ValueError('Memory budget exceeded')
                    if stage == 4 and any(v['version'] != 2 for v in memory.buckets['A']):
                        raise ValueError('Stale correction feedback retained')
                    for g in run.groups_at(stage, True):
                        stored = {key(v) for bucket in memory.buckets.values() for v in bucket}
                        for w in data[g]:
                            for phase in range(3):
                                item = case(w, phase, 'A', 1)
                                if key(item) in stored:
                                    raise ValueError('Test query found in answer cache')
            old_detail = run.final_old(model, old_cached, old)
            if old_detail != detail['final_old']:
                raise ValueError('Full J7 regression replay mismatch')
            scalar_outputs += sum(len(v['predictions']) * 3 * len(v['predictions'][0][0])
                                  for v in old_detail['test'].values())
            scalar_outputs += sum(len(p) * 3 * len(p[0][0])
                                  for group in old_detail['pair_predictions'].values() for p in group.values())
            before = torch.load(args.run / f"{mode}-{row['seed']}-resume-before.pt", weights_only=True)
            after = torch.load(args.run / f"{mode}-{row['seed']}-resume-after.pt", weights_only=True)
            restored = ContinualCircuit(base, row['seed'])
            optimizer, memory = restore_learning(restored, before, mode, cfg, 3)
            examples = stream(data['train/B'], 'B', 1, cfg['order_seed'] + 2)
            offset = before['next_offset']; current = examples[offset:offset + cfg['batch_size']]
            train_chunk(restored, optimizer, mode, current, memory, cfg)
            continued = learning_state(restored, optimizer, memory, 2, offset + len(current))
            exact = tensor_tree_equal(continued, after)
            continuation[f"{mode}-{row['seed']}"] = exact
            print(json.dumps({'replayed': mode, 'seed': row['seed'], 'five_states': True,
                              'learning_resume_exact': exact}), flush=True)
    summary = summarize(rows, data, cfg)
    if summary != json.loads((args.run / 'summary.json').read_text()) or gates(summary, cfg) != json.loads((args.run / 'gates.json').read_text()):
        raise ValueError('Summary or gate mismatch')
    write(args.run / 'verification.json', {'audit_kind': 'posthoc_complete_review',
        'all_learning_continuations_exact': all(continuation.values()),
        'stage_checkpoints': states, 'scalar_node_outputs': scalar_outputs,
        'exact_learning_continuations': continuation, 'seed0_development_equal': dev_equal,
        'max_feedback_memory_bytes': memory_max, 'independent_truth': True,
        'data_regeneration': True, 'frozen_sources': True, 'integrity_negative_controls': negative})


if __name__ == '__main__':
    main()
