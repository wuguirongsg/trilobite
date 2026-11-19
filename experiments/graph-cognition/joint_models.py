"""One shared node update/readout: roots and derived nodes use the same cell."""

import math
import torch
from torch import nn


class UnifiedGraph(nn.Module):
    def __init__(self, voltage=False):
        super().__init__()
        self.voltage = voltage
        self.width = 16 if voltage else 12
        d = self.width
        self.relations = nn.Parameter(torch.randn(6, d, d) / math.sqrt(d))
        if voltage:
            self.encoder = nn.Parameter(torch.randn(3, d) * .5 + 1)
            self.recurrent = nn.Parameter(torch.randn(d, d) / math.sqrt(d))
        else:
            self.cell = nn.GRUCell(d + 3, d)
        self.readout = nn.Linear(d, 4)

    def forward(self, inputs, intervention="none"):
        h = self.relations.new_zeros(inputs["nodes"], self.width)
        voltage = torch.zeros_like(h)
        relation = inputs["rel"] if intervention != "untyped" else torch.zeros_like(inputs["rel"])
        weights = self.relations[relation]
        selected = self.relations.new_zeros(inputs["batch"], 2, self.width)
        for tick in range(inputs["events"].shape[1]):
            if intervention == "reset_each_tick":
                h, voltage = torch.zeros_like(h), torch.zeros_like(voltage)
            if intervention == "no_messages":
                incoming = torch.zeros_like(h)
            else:
                message = torch.bmm(h[inputs["src"]].unsqueeze(1), weights).squeeze(1)
                incoming = torch.zeros_like(h).index_add(0, inputs["dst"], message)
            observation = inputs["events"][:, tick].reshape(inputs["nodes"], 3)
            if self.voltage:
                voltage = .5 * voltage + incoming + h @ self.recurrent + observation @ self.encoder
                h = torch.sigmoid(5 * (voltage - 1))
                voltage = voltage - h.detach()
            else:
                h = self.cell(torch.cat((observation, incoming), dim=1), h)
            final = torch.stack((h[inputs["memory"]], h[inputs["target"]]), dim=1)
            if intervention == "reset_at_query":
                final = torch.zeros_like(final)
            selected = torch.where((inputs["lengths"] == tick + 1).view(-1, 1, 1), final, selected)
        return self.readout(selected)
