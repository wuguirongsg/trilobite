"""J2: a shared GRU with an optional explicit evidence-presence state.

The guard computes support reachability, not relation truth or confidence.
Relation transformations remain learned; no permutation table is imported.
"""

import torch

from joint_models import UnifiedGraph


class EvidenceGraph(UnifiedGraph):
    def __init__(self, guarded=False):
        super().__init__(voltage=False)
        self.guarded = guarded

    def forward(self, inputs, intervention="none"):
        if not self.guarded or intervention == "no_guard":
            return super().forward(inputs, "none" if intervention == "no_guard" else intervention)
        h = self.relations.new_zeros(inputs["nodes"], self.width)
        known = torch.zeros(inputs["nodes"], dtype=torch.bool)
        relation = inputs["rel"] if intervention != "untyped" else torch.zeros_like(inputs["rel"])
        weights = self.relations[relation]
        selected = self.relations.new_zeros(inputs["batch"], 2, 4)
        for tick in range(inputs["events"].shape[1]):
            if intervention == "reset_each_tick":
                h, known = torch.zeros_like(h), torch.zeros_like(known)
            observation = inputs["events"][:, tick].reshape(inputs["nodes"], 3)
            received = torch.zeros_like(known, dtype=torch.long)
            incoming = torch.zeros_like(h)
            if intervention != "no_messages":
                message = torch.bmm(h[inputs["src"]].unsqueeze(1), weights).squeeze(1)
                incoming.index_add_(0, inputs["dst"], message)
                received.index_add_(0, inputs["dst"], known[inputs["src"]].long())
            known = known | observation.any(dim=1) | (received > 0)
            h = self.cell(torch.cat((observation, incoming), dim=1), h)
            h = h * known.unsqueeze(1)
            indices = torch.stack((inputs["memory"], inputs["target"]), dim=1)
            logits = self.readout(h[indices])
            mask = known[indices]
            # An explicit support bit, not a learned calibrated probability.
            unknown = logits.new_full(logits.shape, -10000)
            unknown[:, :, 0] = 0
            logits = torch.cat((logits[:, :, :1] * 0 - 10000, logits[:, :, 1:]), dim=2)
            logits = torch.where(mask.unsqueeze(2), logits, unknown)
            selected = torch.where((inputs["lengths"] == tick + 1).view(-1, 1, 1), logits, selected)
        return selected
