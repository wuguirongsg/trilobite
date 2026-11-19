"""J3: an explicitly event-triggered write/hold graph, with learned values."""

import torch
from revision_models import EvidenceGraph


class HoldingGraph(EvidenceGraph):
    def __init__(self, event_driven=False):
        super().__init__(guarded=True)
        self.event_driven = event_driven

    def forward(self, inputs, intervention='none'):
        if not self.event_driven or intervention == 'clocked':
            return super().forward(inputs, 'none' if intervention == 'clocked' else intervention)
        h = self.relations.new_zeros(inputs['nodes'], self.width)
        known = torch.zeros(inputs['nodes'], dtype=torch.bool)
        dirty = torch.zeros_like(known)
        relation = inputs['rel'] if intervention != 'untyped' else torch.zeros_like(inputs['rel'])
        weights = self.relations[relation]
        selected = self.relations.new_zeros(inputs['batch'], 2, 4)
        for tick in range(inputs['events'].shape[1]):
            if intervention == 'reset_each_tick':
                h, known, dirty = torch.zeros_like(h), torch.zeros_like(known), torch.zeros_like(dirty)
            observation = inputs['events'][:, tick].reshape(inputs['nodes'], 3)
            received = torch.zeros(inputs['nodes'], dtype=torch.long)
            incoming = torch.zeros_like(h)
            if intervention != 'no_messages':
                message = torch.bmm(h[inputs['src']].unsqueeze(1), weights).squeeze(1)
                message = message * dirty[inputs['src']].unsqueeze(1)
                incoming.index_add_(0, inputs['dst'], message)
                received.index_add_(0, inputs['dst'], dirty[inputs['src']].long())
            active = observation.any(dim=1) | (received > 0)
            known = known | active
            proposed = self.cell(torch.cat((observation, incoming), dim=1), h)
            h = torch.where(active.unsqueeze(1), proposed, h)
            h = h * known.unsqueeze(1)
            dirty = active
            indices = torch.stack((inputs['memory'], inputs['target']), dim=1)
            logits = self.readout(h[indices])
            unknown = logits.new_full(logits.shape, -10000)
            unknown[:, :, 0] = 0
            logits = torch.cat((logits[:, :, :1] * 0 - 10000, logits[:, :, 1:]), dim=2)
            logits = torch.where(known[indices].unsqueeze(2), logits, unknown)
            selected = torch.where((inputs['lengths'] == tick + 1).view(-1, 1, 1), logits, selected)
        return selected
