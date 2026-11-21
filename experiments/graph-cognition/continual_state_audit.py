"""Posthoc accounting and diagnosis; never changes E3a training or frozen gates."""

import argparse
import gzip
import json
from pathlib import Path

import torch

import continual_run as run
from continual_memory import FeedbackMemory, stream
from continual_models import ContinualCircuit
from continual_train import (anchors, learning_state, optimizer_for, restore_learning,
                             tensor_tree_equal, train_chunk)
import evidence_worlds as worlds
from evidence_run import write


def load(path):
    return torch.load(path, weights_only=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--development', type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute() or not args.development.is_absolute():
        parser.error('Absolute paths required')
    meta = json.loads((args.run / 'metadata.json').read_text())
    cfg = meta['config']; run.validate_sources(meta)
    with gzip.open(args.run / 'results.json.gz', 'rt') as f:
        rows = json.load(f)
    with gzip.open(args.development / 'results.json.gz', 'rt') as f:
        development = json.load(f)[0]
    with gzip.open(args.run / 'data.json.gz', 'rt') as f:
        data = {k: [worlds.EvidenceWorld(**v) for v in values] for k, values in json.load(f).items()}
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    old = run.load_old(False)
    audit = {'posthoc': True, 'finite_states': 0, 'finite_losses': 0,
             'same_retained_feedback': True, 'modular_core_isolated': True,
             'modular_inactive_slots_isolated': True, 'seed0_traces_and_curves_equal': True,
             'peak_memory_bytes': 0, 'peak_memory_count': 0, 'continuation_diagnosis': {}}
    for row in rows:
        seed = row['seed']; base = run.load_base(cfg, seed)
        for stage in range(5):
            states = {mode: load(args.run / f'{mode}-{seed}-stage{stage}.pt') for mode in cfg['modes']}
            for state in states.values():
                assert all(torch.isfinite(t).all() for t in state['model'].values())
                audit['finite_states'] += 1
            state = states['modular']['model']
            assert all(torch.equal(state['core.' + k], v) for k, v in base.items())
            if stage:
                assert all(tensor_tree_equal(states['frozen']['memory']['buckets'], s['memory']['buckets'])
                           for s in states.values())
                prior = load(args.run / f'modular-{seed}-stage{stage-1}.pt')['model']
                active = (0, 1, 2, 0)[stage - 1]
                for bank in ('new_relations', 'new_bias'):
                    assert all(torch.equal(state[f'{bank}.{i}'], prior[f'{bank}.{i}'])
                               for i in range(3) if i != active)
        for mode in cfg['modes']:
            detail = row['models'][mode]
            for stage in detail['stages']:
                assert [t['offset'] for t in stage['trace']] == list(range(0, 576, 24))
                assert stage['feedback_queries'] == 576
                for record in stage['trace']:
                    assert len(record['loss']) == (0 if mode == 'frozen' else 6)
                    assert all(torch.isfinite(torch.tensor(record['loss'])))
                    audit['finite_losses'] += len(record['loss'])
                    audit['peak_memory_bytes'] = max(audit['peak_memory_bytes'], record['memory_bytes'])
                    audit['peak_memory_count'] = max(audit['peak_memory_count'], record['memory_count'])
            if seed == 0:
                for a, b in zip(detail['stages'], development['models'][mode]['stages']):
                    assert a['trace'] == b['trace'] and a['curve'] == b['curve']

        # Reconstruct the original modular trajectory only up to the chosen cut.
        # This diagnoses omitted state without retraining or rescoring a candidate.
        torch.manual_seed(seed)
        model = ContinualCircuit(base, seed)
        memory = FeedbackMemory(cfg['memory_quota'], cfg['memory_bytes'], cfg['memory_seed'] + seed)
        for item in anchors(old['train_mixed'], cfg['anchor_seed']):
            memory.add(item)
        optimizer = optimizer_for(model, 'modular', cfg, 2)
        examples = stream(data['train/A'], 'A', 1, cfg['order_seed'] + 1)
        for offset in range(0, len(examples), cfg['batch_size']):
            train_chunk(model, optimizer, 'modular', examples[offset:offset + cfg['batch_size']], memory, cfg)
        optimizer = optimizer_for(model, 'modular', cfg, 3)
        examples = stream(data['train/B'], 'B', 1, cfg['order_seed'] + 2)
        cut = cfg['resume_offset']
        for offset in range(0, cut, cfg['batch_size']):
            train_chunk(model, optimizer, 'modular', examples[offset:offset + cfg['batch_size']], memory, cfg)
        before = load(args.run / f'modular-{seed}-resume-before.pt')
        after = load(args.run / f'modular-{seed}-resume-after.pt')
        assert tensor_tree_equal(learning_state(model, optimizer, memory, 2, cut), before)
        stale = {n: p.grad.clone() for n, p in model.named_parameters()
                 if not p.requires_grad and p.grad is not None}
        restored = ContinualCircuit(base, seed)
        # Reload because Adam may retain references to loaded moment tensors.
        before = load(args.run / f'modular-{seed}-resume-before.pt')
        opt, mem = restore_learning(restored, before, 'modular', cfg, 3)
        current = examples[cut:cut + cfg['batch_size']]
        train_chunk(restored, opt, 'modular', current, mem, cfg)
        without = tensor_tree_equal(learning_state(restored, opt, mem, 2, cut + len(current)), after)
        delta = max(float((restored.state_dict()[k] - v).abs().max()) for k, v in after['model'].items())
        before = load(args.run / f'modular-{seed}-resume-before.pt')
        opt, mem = restore_learning(restored, before, 'modular', cfg, 3)
        # The only extra input is the omitted inactive gradients from the
        # independently reproduced prefix. No gold or future feedback is used.
        for n, p in restored.named_parameters():
            p.grad = stale[n].clone() if n in stale else None
        train_chunk(restored, opt, 'modular', current, mem, cfg)
        with_stale = tensor_tree_equal(learning_state(restored, opt, mem, 2, cut + len(current)), after)
        assert with_stale
        audit['continuation_diagnosis'][str(seed)] = {
            'prefix_exact': True, 'without_inactive_gradients_exact': without,
            'with_reconstructed_inactive_gradients_exact': with_stale,
            'inactive_gradient_names': list(stale),
            'inactive_gradient_norm': float(torch.linalg.vector_norm(torch.cat([v.flatten() for v in stale.values()]))),
            'without_gradient_max_parameter_delta': delta}
        print(json.dumps({'seed': seed, 'stale_gradient_cause_reproduced': with_stale}), flush=True)
    assert audit['peak_memory_count'] <= 64 and audit['peak_memory_bytes'] <= cfg['memory_bytes']
    assert any(not v['without_inactive_gradients_exact'] for v in audit['continuation_diagnosis'].values())
    write(args.run / 'state_audit.json', audit)


if __name__ == '__main__':
    main()
