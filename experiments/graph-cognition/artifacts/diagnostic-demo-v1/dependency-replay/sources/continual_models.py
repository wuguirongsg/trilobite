"""E3a extends a frozen J7 checkpoint with three unknown relation slots."""

from copy import deepcopy

import torch
from torch import nn

from attention_models import AttentionCircuit


class ContinualCircuit(nn.Module):
    def __init__(self, state, seed):
        super().__init__()
        self.core = AttentionCircuit('softmax')
        self.core.load_state_dict(state)
        generator = torch.Generator().manual_seed(8100000 + seed)
        self.new_relations = nn.ParameterList([
            nn.Parameter(state['relations'][0].clone() + .01 * torch.randn(16, 16, generator=generator))
            for _ in range(3)])
        self.new_bias = nn.ParameterList([nn.Parameter(torch.zeros(2)) for _ in range(3)])

    def forward(self, inputs, intervention='none'):
        overrides = {'relations': torch.cat((self.core.relations, torch.stack(list(self.new_relations))), 0),
                     'relation_bias': torch.cat((self.core.relation_bias, torch.stack(list(self.new_bias))), 0)}
        return torch.func.functional_call(self.core, overrides, (inputs, intervention))

    def configure(self, mode, predicate):
        for p in self.parameters():
            p.requires_grad_(mode in ('naive', 'replay'))
        if mode == 'modular':
            self.new_relations[predicate - 2].requires_grad_(True)
            self.new_bias[predicate - 2].requires_grad_(True)
        if mode not in ('frozen', 'naive', 'replay', 'modular'):
            raise ValueError(mode)

    def clone_state(self):
        return deepcopy(self.state_dict())
