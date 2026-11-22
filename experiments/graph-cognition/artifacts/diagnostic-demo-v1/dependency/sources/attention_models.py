"""J7: local relation-aware Q/K attention; not a full Transformer or SNN."""

import math

import torch
from torch import nn

from arity_models import ArityCircuit


class AttentionCircuit(nn.Module):
    def __init__(self, aggregation, width=16):
        super().__init__()
        if aggregation not in ('max', 'softmax', 'sigmoid'):
            raise ValueError(aggregation)
        if width % 2:
            raise ValueError('Two heads require even width')
        self.aggregation, self.width = aggregation, width
        # Same initialization order as J6 for the shared 16-dimensional core.
        self.relations = nn.Parameter(torch.randn(2, width, width) / math.sqrt(width))
        self.cell = nn.GRUCell(width + 8, width)
        self.readout = nn.Linear(width, 4)
        if aggregation != 'max':
            self.query = nn.Linear(width + 4, width, bias=False)
            self.key = nn.Linear(width, width, bias=False)
            self.relation_bias = nn.Parameter(torch.zeros(2, 2))

    def aggregate(self, messages, h, ops, dst, rel, uniform=False):
        nodes, width = len(h), self.width
        incoming = torch.zeros_like(h)
        if not len(dst):
            return incoming
        if self.aggregation == 'max':
            return incoming.scatter_reduce(0, dst[:, None].expand(-1, width), messages,
                                           reduce='amax', include_self=False)
        q = self.query(torch.cat((h, ops), 1))[dst].reshape(-1, 2, width // 2)
        k = self.key(messages).reshape(-1, 2, width // 2)
        logits = (q * k).sum(2) / math.sqrt(width // 2) + self.relation_bias[rel]
        if uniform:
            logits = torch.zeros_like(logits)
        if self.aggregation == 'softmax':
            index = dst[:, None].expand(-1, 2)
            maxima = logits.new_full((nodes, 2), -torch.inf).scatter_reduce(
                0, index, logits, reduce='amax', include_self=True)
            # Detaching the stabilizer preserves softmax gradients, avoids tie artifacts.
            numer = (logits - maxima[dst].detach()).exp()
            denom = logits.new_zeros(nodes, 2).index_add(0, dst, numer)
            weights = numer / denom[dst].clamp_min(torch.finfo(logits.dtype).tiny)
        else:
            weights = logits.sigmoid()
        values = messages.reshape(-1, 2, width // 2)
        return incoming.index_add(0, dst, (weights[:, :, None] * values).reshape(-1, width))

    def forward(self, inputs, intervention='none'):
        width = self.width
        h = self.relations.new_zeros(inputs['nodes'], width)
        dirty = torch.zeros(inputs['nodes'], dtype=torch.bool)
        stored = self.relations.new_zeros(len(inputs['src']), width)
        rel = inputs['rel'] if intervention != 'untyped' else torch.zeros_like(inputs['rel'])
        weights = self.relations[rel]
        ops = inputs['ops'] if intervention != 'untyped_gates' else inputs['ops'] * 0
        selected = self.relations.new_zeros(inputs['batch'], inputs['n'], 4)
        for tick in range(inputs['events'].shape[1]):
            incoming = torch.zeros_like(h)
            received = torch.zeros(inputs['nodes'], dtype=torch.long)
            if intervention != 'no_messages':
                pulse = dirty[inputs['src']]
                stored = torch.where(pulse[:, None], h[inputs['src']], stored)
                messages = torch.bmm(stored.unsqueeze(1), weights).squeeze(1)
                incoming = self.aggregate(messages, h, ops, inputs['dst'], rel,
                                          intervention == 'uniform_attention')
                received.index_add_(0, inputs['dst'], pulse.long())
            obs = inputs['events'][:, tick].reshape(inputs['nodes'], 4)
            active = obs.any(1) | (received > 0)
            if tick == 0:
                active = torch.ones_like(active)
            proposed = self.cell(torch.cat((obs, incoming, ops), 1), h)
            h = torch.where(active[:, None], proposed, h)
            dirty = active
            logits = self.readout(h).reshape(inputs['batch'], inputs['n'], 4)
            selected = torch.where((inputs['lengths'] == tick + 1).view(-1, 1, 1), logits, selected)
        return selected


def build(variant):
    if variant == 'max16_mixed':
        return ArityCircuit('max')
    if variant == 'max18_mixed':
        return AttentionCircuit('max', 18)
    return AttentionCircuit(variant.split('_')[0])
