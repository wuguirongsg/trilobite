"""Relation message passing with matched continuous and LIF update cores.

Inputs contain edges, the query endpoints, and a source stimulus. No path,
intermediate state, target label, or oracle transformation is a model input.
"""

import math
import torch
from torch import nn


class Spike(torch.autograd.Function):
    @staticmethod
    def forward(ctx, voltage):
        ctx.save_for_backward(voltage)
        return (voltage >= 0).to(voltage.dtype)

    @staticmethod
    def backward(ctx, gradient):
        voltage, = ctx.saved_tensors
        return gradient / (1 + 5 * voltage.abs()).square()


def collate(worlds):
    batch = len(worlds)
    n = worlds[0].n
    # A flattened edge list allows different graph sizes/edge counts per world.
    src, dst, rel = [], [], []
    for i, world in enumerate(worlds):
        for a, b, r in world.edges:
            src.append(i * n + a)
            dst.append(i * n + b)
            rel.append(r)
    bag = []
    for world in worlds:
        features = [0.0] * 18
        for a, b, relation in world.edges:
            features[relation] += 1 / len(world.edges)
            if a == world.source:
                features[6 + relation] += 1
            if b == world.target:
                features[12 + relation] += 1
        bag.append(features)
    return {
        "src": torch.tensor(src), "dst": torch.tensor(dst), "rel": torch.tensor(rel),
        "source": torch.tensor([i * n + w.source for i, w in enumerate(worlds)]),
        "target": torch.tensor([i * n + w.target for i, w in enumerate(worlds)]),
        "nodes": batch * n, "batch": batch, "bag": torch.tensor(bag),
    }


class GraphNetwork(nn.Module):
    def __init__(self, kind, width=12, ticks=12):
        super().__init__()
        self.kind = kind
        self.width = width
        self.ticks = ticks
        self.weight = nn.Parameter(torch.randn(6, width, width) / math.sqrt(width))
        self.stimulus = nn.Parameter(torch.randn(width) * 0.5 + 1)
        self.readout = nn.Linear(width, 3)

    def forward(self, inputs, intervention="none"):
        shape = inputs["nodes"], self.width
        activity = self.weight.new_zeros(shape)
        voltage = self.weight.new_zeros(shape)
        total = self.weight.new_zeros(inputs["batch"], self.width)
        ticks = 1 if intervention == "one_tick" else self.ticks
        relation = inputs["rel"]
        if intervention == "no_relation":
            relation = torch.zeros_like(relation)
        weight = self.weight[relation]
        drive = self.weight.new_zeros(shape)
        drive[inputs["source"]] = self.stimulus
        count = 0.0
        for _ in range(ticks):
            if intervention == "no_messages":
                incoming = torch.zeros_like(activity)
            else:
                message = torch.bmm(activity[inputs["src"]].unsqueeze(1), weight).squeeze(1)
                incoming = torch.zeros_like(activity).index_add(0, inputs["dst"], message)
            decay = 0.0 if intervention == "no_membrane" else 0.5
            voltage = decay * voltage + incoming + drive
            if self.kind == "lif":
                activity = Spike.apply(voltage - 1)
            else:
                activity = torch.sigmoid(5 * (voltage - 1))
            # Identical reset in continuous control and hard-spike candidate.
            voltage = voltage - activity.detach()
            total = total + activity[inputs["target"]]
            if not self.training:
                count += float(activity.detach().sum())
        logits = self.readout(total / ticks)
        return logits, {"activity_sum": count, "ticks": ticks}


class Diffusion(nn.Module):
    """Untyped spreading activation plus learned linear target-state readout."""

    def __init__(self, ticks=12):
        super().__init__()
        self.ticks = ticks
        self.readout = nn.Linear(ticks, 3)

    def forward(self, inputs, intervention="none"):
        activity = torch.zeros(inputs["nodes"])
        activity[inputs["source"]] = 1
        targets = []
        for _ in range(self.ticks):
            incoming = torch.zeros_like(activity).index_add(0, inputs["dst"], activity[inputs["src"]])
            activity = incoming.clamp(max=1)
            targets.append(activity[inputs["target"]])
        return self.readout(torch.stack(targets, dim=1)), {}


class RelationBag(nn.Module):
    """No message passing: relation histogram and query endpoint neighborhoods."""

    def __init__(self):
        super().__init__()
        self.readout = nn.Sequential(nn.Linear(18, 40), nn.Tanh(), nn.Linear(40, 3))

    def forward(self, inputs, intervention="none"):
        return self.readout(inputs["bag"]), {}
