"""E3b clears gradients at boundaries and clips only the active parameter set."""

from collections import Counter
from copy import deepcopy

import torch

from continual_memory import collate
from continual_train import anchors, tensor_tree_equal
from continual_train import learning_state as previous_state
from retention_memory import FeedbackMemory

MODES = ('full_all', 'full_past', 'relation_all', 'relation_past')


def optimizer_for(model, mode, config, predicate):
    if mode not in MODES:
        raise ValueError(mode)
    model.zero_grad(set_to_none=True)
    model.configure('replay' if mode.startswith('full_') else 'modular', predicate)
    return torch.optim.Adam([p for p in model.parameters() if p.requires_grad],
                            lr=config['learning_rate'], weight_decay=0)


def train_chunk(model, optimizer, mode, current, memory, config):
    families = {v['family'] for v in current}
    if mode not in MODES or len(families) != 1:
        raise ValueError('One current task and a registered mode required')
    family = next(iter(families))
    inputs, labels, target = collate(current)
    model.eval()
    with torch.no_grad():
        before = model(inputs)[torch.arange(len(labels)), target].argmax(1).tolist()
    model.train(); losses, counts, norms = [], [], []
    active = [p for p in model.parameters() if p.requires_grad]
    for _ in range(config['steps_per_feedback_batch']):
        replay = (memory.sample_past(len(current), family) if mode.endswith('_past')
                  else memory.sample(len(current)))
        if len(replay) != len(current):
            raise ValueError('Equal current/past batch budget required')
        x, y, t = collate(current + replay)
        model.zero_grad(set_to_none=True)
        loss = torch.nn.functional.cross_entropy(model(x)[torch.arange(len(y)), t], y)
        loss.backward()
        norm = torch.nn.utils.clip_grad_norm_(active, 1, error_if_nonfinite=True)
        optimizer.step()
        # A checkpoint is a quiescent optimizer-step boundary, never a partial
        # backward pass. No gradients need to be serialized at these boundaries.
        model.zero_grad(set_to_none=True)
        losses.append(float(loss.detach())); norms.append(float(norm))
        counts.append(dict(Counter(v['family'] for v in replay)))
    for item in current:
        memory.add(item)
    return {'before': before, 'truth': labels.tolist(), 'uids': [v['origin_uid'] for v in current],
            'phases': [v['phase'] for v in current], 'loss': losses,
            'replay_family_counts': counts, 'active_gradient_norm': norms,
            'memory_count': sum(map(len, memory.buckets.values())), 'memory_bytes': memory.size_bytes()}


def learning_state(model, optimizer, memory, stage, next_offset):
    if any(p.grad is not None for p in model.parameters()):
        raise ValueError('Checkpoint requires a cleared-gradient boundary')
    state = previous_state(model, optimizer, memory, stage, next_offset)
    state['gradient_boundary'] = 'cleared'
    return state


def restore_learning(model, state, mode, config, predicate):
    if state.get('gradient_boundary') != 'cleared':
        raise ValueError('Wrong learning-state boundary')
    model.load_state_dict(state['model'])
    optimizer = optimizer_for(model, mode, config, predicate)
    optimizer.load_state_dict(deepcopy(state['optimizer']))
    memory = FeedbackMemory.restore(state['memory'])
    torch.set_rng_state(state['torch_rng'])
    return optimizer, memory
