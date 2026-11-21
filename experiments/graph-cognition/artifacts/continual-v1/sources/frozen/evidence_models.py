"""Learned four-state messages; explicit edge-cache / tombstone routing controls."""

import math
import torch
from torch import nn


class EvidenceCircuit(nn.Module):
    def __init__(self, cached=True, tombstones=True):
        super().__init__()
        self.cached, self.tombstones = cached, tombstones
        self.width = 16
        self.relations = nn.Parameter(torch.randn(2, 16, 16) / math.sqrt(16))
        self.cell = nn.GRUCell(16 + 9, 16)
        self.readout = nn.Linear(16, 4)

    def forward(self, inputs, intervention='none'):
        h = self.relations.new_zeros(inputs['nodes'], self.width)
        dirty = torch.zeros(inputs['nodes'], dtype=torch.bool)
        direct_known = torch.zeros_like(dirty)
        stored = self.relations.new_zeros(len(inputs['src']), self.width)
        rel = torch.zeros_like(inputs['rel']) if intervention == 'untyped' else inputs['rel']
        weights = self.relations[rel]
        selected = self.relations.new_zeros(inputs['batch'], inputs['n'], 4)
        ops = inputs['ops'] if intervention != 'untyped_gates' else inputs['ops'] * 0
        for tick in range(inputs['events'].shape[1]):
            if intervention == 'reset_each_tick':
                h, dirty, stored = torch.zeros_like(h), torch.zeros_like(dirty), torch.zeros_like(stored)
                direct_known = torch.zeros_like(direct_known)
            incoming = torch.zeros_like(h)
            received = torch.zeros(inputs['nodes'], dtype=torch.long)
            if intervention != 'no_messages':
                pulse = dirty[inputs['src']]
                if self.cached:
                    stored = torch.where(pulse.unsqueeze(1), h[inputs['src']], stored)
                    source = stored
                else:
                    source = h[inputs['src']] * pulse.unsqueeze(1)
                messages = torch.bmm(source.unsqueeze(1), weights).squeeze(1)
                incoming.index_add_(0, inputs['dst'], messages)
                received.index_add_(0, inputs['dst'], pulse.long())
            obs = inputs['events'][:, tick].reshape(inputs['nodes'], 4)
            active = obs.any(dim=1) | (received > 0)
            if tick == 0:
                active = torch.ones_like(active)
            proposed = self.cell(torch.cat((obs, incoming, ops, inputs['degree']), dim=1), h)
            h = torch.where(active.unsqueeze(1), proposed, h)
            retract = (obs[:, 0] > 0) & direct_known
            direct_known = torch.where(obs.any(dim=1), obs[:, 1:].any(dim=1), direct_known)
            dirty = active if self.tombstones else active & ~retract
            logits = self.readout(h).reshape(inputs['batch'], inputs['n'], 4)
            selected = torch.where((inputs['lengths'] == tick + 1).view(-1, 1, 1), logits, selected)
        return selected
