"""Online minibatch feedback, bounded replay and versioned learning-state receipts."""

from copy import deepcopy
import random

import torch

from continual_memory import FeedbackMemory, case, collate


def anchors(examples, seed):
    order = list(examples); random.Random(seed).shuffle(order)
    counts, result = [0] * 4, []
    for world in order:
        label = world.labels[0][world.target]
        if counts[label] < 4:
            result.append(case(world, 0, 'base', 0)); counts[label] += 1
    if counts != [4] * 4:
        raise ValueError('Missing anchor class')
    return result


def optimizer_for(model, mode, config, predicate):
    model.configure(mode, predicate)
    parameters = [p for p in model.parameters() if p.requires_grad]
    return torch.optim.Adam(parameters, lr=config['learning_rate'], weight_decay=0) if parameters else None


def train_chunk(model, optimizer, mode, current, memory, config):
    inputs, labels, target = collate(current)
    row = torch.arange(len(labels))
    model.eval()
    with torch.no_grad():
        before = model(inputs)[row, target].argmax(1).tolist()
    losses = []
    if optimizer is not None:
        model.train()
        for _ in range(config['steps_per_feedback_batch']):
            replay = memory.sample(len(current)) if mode == 'replay' else []
            batch = current + (replay if replay else current)
            x, y, t = collate(batch)
            logits = model(x)[torch.arange(len(y)), t]
            loss = torch.nn.functional.cross_entropy(logits, y)
            optimizer.zero_grad(); loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1)
            optimizer.step(); losses.append(float(loss.detach()))
    for item in current:
        memory.add(item)
    return {'before': before, 'truth': labels.tolist(), 'uids': [v['origin_uid'] for v in current],
            'phases': [v['phase'] for v in current], 'loss': losses,
            'memory_count': sum(map(len, memory.buckets.values())), 'memory_bytes': memory.size_bytes()}


def learning_state(model, optimizer, memory, stage, next_offset):
    return {'model': deepcopy(model.state_dict()),
            'optimizer': deepcopy(optimizer.state_dict()) if optimizer is not None else None,
            'memory': memory.state(), 'stage': stage, 'next_offset': next_offset,
            'torch_rng': torch.get_rng_state()}


def restore_learning(model, state, mode, config, predicate):
    model.load_state_dict(state['model'])
    optimizer = optimizer_for(model, mode, config, predicate)
    if optimizer is not None:
        optimizer.load_state_dict(state['optimizer'])
    memory = FeedbackMemory.restore(state['memory'])
    torch.set_rng_state(state['torch_rng'])
    return optimizer, memory


def tensor_tree_equal(a, b):
    if isinstance(a, torch.Tensor):
        return isinstance(b, torch.Tensor) and torch.equal(a, b)
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(tensor_tree_equal(v, b[k]) for k, v in a.items())
    if isinstance(a, (list, tuple)):
        return type(a) is type(b) and len(a) == len(b) and all(tensor_tree_equal(x, y) for x, y in zip(a, b))
    return a == b
