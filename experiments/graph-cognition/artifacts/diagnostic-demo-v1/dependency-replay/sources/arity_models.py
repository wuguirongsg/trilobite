"""J6 sum/max over the same learned messages, without a degree feature."""

import math
import torch
from torch import nn


class ArityCircuit(nn.Module):
    def __init__(self, aggregation):
        super().__init__()
        if aggregation not in ('sum', 'max'):
            raise ValueError(aggregation)
        self.aggregation = aggregation
        self.relations = nn.Parameter(torch.randn(2, 16, 16) / math.sqrt(16))
        self.cell = nn.GRUCell(24, 16)
        self.readout = nn.Linear(16, 4)

    def forward(self, inputs, intervention='none'):
        h = self.relations.new_zeros(inputs['nodes'], 16)
        dirty = torch.zeros(inputs['nodes'], dtype=torch.bool)
        stored = self.relations.new_zeros(len(inputs['src']), 16)
        rel = inputs['rel'] if intervention != 'untyped' else torch.zeros_like(inputs['rel'])
        weights = self.relations[rel]
        ops = inputs['ops'] if intervention != 'untyped_gates' else inputs['ops'] * 0
        selected = self.relations.new_zeros(inputs['batch'], inputs['n'], 4)
        for tick in range(inputs['events'].shape[1]):
            incoming = torch.zeros_like(h)
            received = torch.zeros(inputs['nodes'], dtype=torch.long)
            if intervention != 'no_messages':
                pulse = dirty[inputs['src']]
                stored = torch.where(pulse.unsqueeze(1), h[inputs['src']], stored)
                messages = torch.bmm(stored.unsqueeze(1), weights).squeeze(1)
                if self.aggregation == 'sum':
                    incoming.index_add_(0, inputs['dst'], messages)
                else:
                    # include_self=False preserves negative maxima; empty leaves retain zero.
                    incoming = incoming.scatter_reduce(0, inputs['dst'].unsqueeze(1).expand(-1, 16),
                                                       messages, reduce='amax', include_self=False)
                received.index_add_(0, inputs['dst'], pulse.long())
            obs = inputs['events'][:, tick].reshape(inputs['nodes'], 4)
            active = obs.any(1) | (received > 0)
            if tick == 0:
                active = torch.ones_like(active)
            proposed = self.cell(torch.cat((obs, incoming, ops), 1), h)
            h = torch.where(active.unsqueeze(1), proposed, h)
            dirty = active
            logits = self.readout(h).reshape(inputs['batch'], inputs['n'], 4)
            selected = torch.where((inputs['lengths'] == tick + 1).view(-1, 1, 1), logits, selected)
        return selected
