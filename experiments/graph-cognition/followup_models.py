"""Controlled activation/voltage factors and small addressed memory graphs."""

import math
import torch
from torch import nn

from models import GraphNetwork


class MatchedActivity(torch.autograd.Function):
    """Different forward activations, identical surrogate derivatives."""

    @staticmethod
    def forward(ctx, voltage, binary):
        ctx.save_for_backward(voltage)
        return (voltage >= 0).to(voltage.dtype) if binary else torch.sigmoid(5 * voltage)

    @staticmethod
    def backward(ctx, gradient):
        voltage, = ctx.saved_tensors
        return gradient / (1 + 5 * voltage.abs()).square(), None


FACTORS = {
    "smooth_mem": (False, True), "smooth_no_mem": (False, False),
    "spike_mem": (True, True), "spike_no_mem": (True, False),
}


class ControlledGraph(GraphNetwork):
    """Same 915 parameters/recipe as E1a; factorial forward controls."""

    def __init__(self, variant, width=12, ticks=12):
        binary, retained = FACTORS[variant]
        super().__init__("lif" if binary else "continuous", width, ticks)
        self.binary = binary
        self.retained = retained

    def forward(self, inputs, intervention="none"):
        activity = self.weight.new_zeros(inputs["nodes"], self.width)
        voltage = torch.zeros_like(activity)
        total = self.weight.new_zeros(inputs["batch"], self.width)
        weight = self.weight[inputs["rel"]]
        drive = torch.zeros_like(activity)
        drive[inputs["source"]] = self.stimulus
        for _ in range(self.ticks):
            message = torch.bmm(activity[inputs["src"]].unsqueeze(1), weight).squeeze(1)
            incoming = torch.zeros_like(activity).index_add(0, inputs["dst"], message)
            voltage = (0.5 if self.retained else 0) * voltage + incoming + drive
            activity = MatchedActivity.apply(voltage - 1, self.binary)
            voltage = voltage - activity.detach()
            total = total + activity[inputs["target"]]
        return self.readout(total / self.ticks), {}


class MemoryGraph(nn.Module):
    """Per entity: observation population -> memory population + self-loop.

    This deliberately small topology is equivalent to a shared bank of recurrent
    cells. It isolates memory, not cross-entity relational reasoning. Only the
    final queried population is read, with no access to the observation history.
    """

    def __init__(self, variant, width=12):
        super().__init__()
        self.binary, self.retained = FACTORS[variant]
        self.width = width
        self.encoder = nn.Parameter(torch.randn(2, width) * .5 + 1)
        self.observation_edge = nn.Parameter(torch.randn(width, width) / math.sqrt(width))
        self.recurrent_edge = nn.Parameter(torch.randn(width, width) / math.sqrt(width))
        self.readout = nn.Linear(width, 3)

    def forward(self, inputs, intervention="none"):
        events, lengths, query = inputs["events"], inputs["lengths"], inputs["query"]
        b, _, n, _ = events.shape
        shape = b, n, self.width
        obs_voltage = self.encoder.new_zeros(shape)
        voltage = torch.zeros_like(obs_voltage)
        activity = torch.zeros_like(voltage)
        selected = self.encoder.new_zeros(b, self.width)
        batch_ids = torch.arange(b)
        decay = .5 if self.retained and intervention != "zero_membrane" else 0
        for tick in range(events.shape[1]):
            if intervention == "reset_each_tick":
                obs_voltage = torch.zeros_like(obs_voltage)
                voltage = torch.zeros_like(voltage)
                activity = torch.zeros_like(activity)
            obs_voltage = decay * obs_voltage + events[:, tick] @ self.encoder
            observed = MatchedActivity.apply(obs_voltage - 1, self.binary)
            obs_voltage = obs_voltage - observed.detach()
            recurrent = activity @ self.recurrent_edge
            if intervention == "no_recurrent":
                recurrent = torch.zeros_like(recurrent)
            voltage = decay * voltage + observed @ self.observation_edge + recurrent
            activity = MatchedActivity.apply(voltage - 1, self.binary)
            voltage = voltage - activity.detach()
            final = activity[batch_ids, query]
            if intervention == "reset_at_query":
                final = torch.zeros_like(final)
            selected = torch.where((lengths == tick + 1).unsqueeze(1), final, selected)
        return self.readout(selected), {}


class GRUMemory(nn.Module):
    """Conventional shared recurrent memory control (315 parameters)."""

    def __init__(self):
        super().__init__()
        self.cell = nn.GRUCell(2, 8)
        self.readout = nn.Linear(8, 3)

    def forward(self, inputs, intervention="none"):
        events, lengths, query = inputs["events"], inputs["lengths"], inputs["query"]
        b, _, n, _ = events.shape
        state = events.new_zeros(b * n, 8)
        selected = events.new_zeros(b, 8)
        for tick in range(events.shape[1]):
            if intervention == "reset_each_tick":
                state = torch.zeros_like(state)
            state = self.cell(events[:, tick].reshape(b * n, 2), state)
            final = state.reshape(b, n, 8)[torch.arange(b), query]
            if intervention == "reset_at_query":
                final = torch.zeros_like(final)
            selected = torch.where((lengths == tick + 1).unsqueeze(1), final, selected)
        return self.readout(selected), {}
