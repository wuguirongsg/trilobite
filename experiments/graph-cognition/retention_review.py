"""E3b full prediction replay, paired coverage and every selected learning continuation."""

import argparse
from copy import deepcopy
import gzip
import json
from pathlib import Path

import torch

import retention_run as run
import retention_worlds as tasks
from continual_models import ContinualCircuit
from retention_memory import FeedbackMemory
from continual_memory import case, key, stream
from retention_train import restore_learning, train_chunk, learning_state, tensor_tree_equal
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
    if run.diagnostic_coverage(data, cfg) != json.loads((args.run / 'coverage.json').read_text()):
        raise ValueError('Diagnostic coverage mismatch')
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
            for stage_detail in detail['stages']:
                if stage_detail['feedback_queries'] != 576 or stage_detail['trainable_parameters'] != (
                        3950 if mode.startswith('full_') else 258):
                    raise ValueError('Feedback or active-parameter budget mismatch')
                if [t['offset'] for t in stage_detail['trace']] != list(range(0, 576, 24)):
                    raise ValueError('Feedback chunk budget mismatch')
                for trace in stage_detail['trace']:
                    if len(trace['loss']) != 6 or not all(torch.isfinite(torch.tensor(trace['loss']))):
                        raise ValueError('Optimizer step budget or finite loss mismatch')
                    if not all(torch.isfinite(torch.tensor(trace['active_gradient_norm']))):
                        raise ValueError('Nonfinite gradient norm')
                    for counts in trace['replay_family_counts']:
                        if sum(counts.values()) != 24:
                            raise ValueError('Replay sample budget mismatch')
                        if mode.endswith('_past') and (stage_detail['name'].replace('A2', 'A') in counts or
                                                       len(set(counts.values())) != 1):
                            raise ValueError('Past-only balanced replay violated')
            base = run.load_base(cfg, row['seed'])
            model = ContinualCircuit(base, row['seed'])
            for stage in range(5):
                checkpoint = torch.load(args.run / f"{mode}-{row['seed']}-stage{stage}.pt", weights_only=True)
                if (checkpoint['mode'], checkpoint['seed'], checkpoint['stage'], checkpoint['config']) != (
                        mode, row['seed'], stage, cfg):
                    raise ValueError('Checkpoint identity mismatch')
                if not all(torch.isfinite(v).all() for v in checkpoint['model'].values()):
                    raise ValueError('Nonfinite parameter')
                if mode.startswith('relation_') and any(not torch.equal(checkpoint['model']['core.' + k], v)
                                                       for k, v in base.items()):
                    raise ValueError('Isolated core changed')
                if stage and mode.startswith('relation_'):
                    prior = torch.load(args.run / f'{mode}-{row["seed"]}-stage{stage-1}.pt', weights_only=True)
                    active = (0, 1, 2, 0)[stage - 1]
                    if any(not torch.equal(checkpoint['model'][f'{bank}.{i}'], prior['model'][f'{bank}.{i}'])
                           for bank in ('new_relations', 'new_bias') for i in range(3) if i != active):
                        raise ValueError('Inactive relation slot changed')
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
                        with gzip.open(args.development / 'results.json.gz', 'rt') as f:
                            dev_result = json.load(f)[0]['models'][mode]['stages'][stage - 1]
                        formal_result = detail['stages'][stage - 1]
                        if any(dev_result[k] != formal_result[k] for k in ('trace', 'curve')):
                            raise ValueError('Development trace or curve diverged')
                if stage:
                    if checkpoint.get('gradient_boundary') != 'cleared':
                        raise ValueError('Uncleared gradient boundary')
                    memory = FeedbackMemory.restore(checkpoint['memory'])
                    other = torch.load(args.run / f'full_all-{row["seed"]}-stage{stage}.pt', weights_only=True)
                    if memory.buckets != other['memory']['buckets']:
                        raise ValueError('Replay policy changed retained samples')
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
            for number, (name, predicate) in enumerate(zip(run.STAGES, run.PREDICATES), 1):
                family, version = ('A', 2) if name == 'A2' else (name, 1)
                examples = stream(data['train/' + name], family, version, cfg['order_seed'] + number)
                for offset in cfg['resume_offsets']:
                    prefix = f'{mode}-{row["seed"]}-stage{number}-offset{offset}'
                    before = torch.load(args.run / (prefix + '-before.pt'), weights_only=True)
                    after = torch.load(args.run / (prefix + '-after.pt'), weights_only=True)
                    restored = ContinualCircuit(base, row['seed'])
                    optimizer, memory = restore_learning(restored, before, mode, cfg, predicate)
                    current = examples[offset:offset + cfg['batch_size']]
                    record = train_chunk(restored, optimizer, mode, current, memory, cfg)
                    record['offset'] = offset
                    continued = learning_state(restored, optimizer, memory, number, offset + len(current))
                    if (not tensor_tree_equal(continued, after) or
                            record != detail['stages'][number - 1]['trace'][offset // cfg['batch_size']]):
                        raise ValueError('Learning-state continuation or receipt mismatch')
                    continuation[prefix] = True
            print(json.dumps({'replayed': mode, 'seed': row['seed'], 'five_states': True,
                              'eight_learning_resumes_exact': True}), flush=True)
    summary = summarize(rows, data, cfg)
    if summary != json.loads((args.run / 'summary.json').read_text()) or gates(summary, cfg) != json.loads((args.run / 'gates.json').read_text()):
        raise ValueError('Summary or gate mismatch')
    write(args.run / 'verification.json', {'all_learning_continuations_exact': all(continuation.values()),
        'stage_checkpoints': states, 'scalar_node_outputs': scalar_outputs,
        'exact_learning_continuations': continuation, 'seed0_development_equal': dev_equal,
        'max_feedback_memory_bytes': memory_max, 'independent_truth': True,
        'data_regeneration': True, 'frozen_sources': True, 'integrity_negative_controls': negative})


if __name__ == '__main__':
    main()
