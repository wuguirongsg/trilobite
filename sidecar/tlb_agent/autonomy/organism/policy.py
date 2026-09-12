"""Recurrent LIF reservoir with a learnable linear readout.

This is a hybrid liquid-state-machine policy (section 4): the internal neurons
integrate, fire and reset (SNN), while the action distribution comes from a
linear readout that is the only part updated online in later slices. The
recurrent and input connections are fixed at construction.

Torch/snnTorch are optional. Importing this module never loads torch; the heavy
import happens in :meth:`SnnPolicy.__init__`, and a missing dependency raises
:class:`OrganismDependencyError` instead of silently falling back to rules.
"""

from __future__ import annotations

import importlib.util
import math
import struct
from dataclasses import dataclass
from typing import Sequence

N_SLOTS = 8
N_ACTIONS = 4
N_NEURONS = 128
FEATURE_DIM = 136
READOUT_OUTPUTS = N_SLOTS * N_ACTIONS + 1  # 8 x 4 actions + WAIT
WAIT_INDEX = READOUT_OUTPUTS - 1
RATE_DECAY = 0.9

BETA_GROUPS: tuple[tuple[int, float], ...] = ((32, 0.8), (64, 0.95), (32, 0.99))


class OrganismDependencyError(RuntimeError):
    """Raised when the optional SNN dependency group is not installed."""


def dependencies_available() -> bool:
    try:
        return (
            importlib.util.find_spec("torch") is not None
            and importlib.util.find_spec("snntorch") is not None
        )
    except (ImportError, ValueError):
        return False


def ensure_available() -> None:
    if not dependencies_available():
        raise OrganismDependencyError(
            "SNN policy requires the optional 'organism' dependency group "
            "(torch + snntorch)"
        )


def lif_step(mem, spk, current, beta, threshold):
    """One LIF step matching snnTorch's subtract reset with reset_delay.

    ``mem_next = beta * mem + current - threshold * spk_prev`` (pre-reset
    membrane is returned, as snnTorch does); ``spk_next = mem_next >= threshold``.
    """
    mem_next = beta * mem + current - threshold * spk
    spk_next = (mem_next >= threshold).to(mem_next.dtype)
    return spk_next, mem_next


@dataclass
class DecisionResult:
    index: int
    probabilities: list[float]
    rate: list[float]


class SnnPolicy:
    """Fixed reservoir + learnable readout over 33 masked actions."""

    n_slots = N_SLOTS
    n_actions = N_ACTIONS
    n_neurons = N_NEURONS
    feature_dim = FEATURE_DIM
    outputs = READOUT_OUTPUTS
    wait_index = WAIT_INDEX

    def __init__(
        self,
        *,
        seed: int = 0,
        temperature: float = 1.0,
        threshold: float = 1.0,
        input_density: float = 0.2,
        recurrent_density: float = 0.1,
        spectral_radius: float = 0.5,
        readout_scale: float = 0.01,
        wait_bias: float = 2.0,
    ) -> None:
        ensure_available()
        import torch

        self._torch = torch
        self.temperature = float(temperature)
        self.threshold = float(threshold)
        generator = torch.Generator().manual_seed(int(seed))
        self._sampler = torch.Generator().manual_seed(int(seed) ^ 0x5F3759DF)

        self.beta = self._build_beta(generator)
        self.w_in = self._build_input(generator, input_density)
        self.w_rec = self._build_recurrent(generator, recurrent_density, spectral_radius)
        self.w_out = torch.randn(
            (READOUT_OUTPUTS, N_NEURONS), generator=generator
        ) * float(readout_scale)
        self.b_out = torch.zeros(READOUT_OUTPUTS)
        self.b_out[WAIT_INDEX] = float(wait_bias)

        self.mem = torch.zeros(N_NEURONS)
        self.spk = torch.zeros(N_NEURONS)
        self.rate = torch.zeros(N_NEURONS)
        self.steps = 0

    # --- construction ----------------------------------------------------

    def _build_beta(self, generator):
        torch = self._torch
        values = []
        for count, beta in BETA_GROUPS:
            values.extend([beta] * count)
        assert len(values) == N_NEURONS
        # Shuffle deterministically so groups are not spatially contiguous.
        order = torch.randperm(N_NEURONS, generator=generator).tolist()
        shuffled = [values[index] for index in order]
        return torch.tensor(shuffled, dtype=torch.float32)

    def _build_input(self, generator, density: float):
        torch = self._torch
        weight = torch.randn((N_NEURONS, FEATURE_DIM), generator=generator)
        mask = (torch.rand((N_NEURONS, FEATURE_DIM), generator=generator) < density).float()
        weight = weight * mask / math.sqrt(FEATURE_DIM * density)
        return weight

    def _build_recurrent(self, generator, density: float, radius: float):
        torch = self._torch
        weight = torch.randn((N_NEURONS, N_NEURONS), generator=generator)
        weight = weight * (torch.rand((N_NEURONS, N_NEURONS), generator=generator) < density).float()
        return _scale_spectral_radius(torch, weight, radius)

    # --- dynamics --------------------------------------------------------

    def forward(self, features: Sequence[float]) -> None:
        torch = self._torch
        x = torch.tensor(list(features), dtype=torch.float32)
        current = self.w_in @ x + self.w_rec @ self.spk
        self.spk, self.mem = lif_step(
            self.mem, self.spk, current, self.beta, self.threshold
        )
        self.rate = RATE_DECAY * self.rate + (1.0 - RATE_DECAY) * self.spk
        self.steps += 1

    def readout_logits(self):
        return self.w_out @ self.rate + self.b_out

    def decide(
        self,
        mask: Sequence[bool],
        *,
        temperature: float | None = None,
    ) -> DecisionResult:
        torch = self._torch
        mask_tensor = torch.tensor(list(mask), dtype=torch.bool)
        if mask_tensor.numel() != READOUT_OUTPUTS:
            raise ValueError(f"mask must have {READOUT_OUTPUTS} entries")
        if not bool(mask_tensor.any()):
            raise ValueError("mask excludes every action including WAIT")
        logits = self.readout_logits()
        temp = float(temperature if temperature is not None else self.temperature)
        logits = logits.masked_fill(~mask_tensor, -1e9) / max(temp, 1e-6)
        probabilities = torch.softmax(logits, dim=0)
        index = int(torch.multinomial(probabilities, 1, generator=self._sampler).item())
        return DecisionResult(
            index=index,
            probabilities=[float(value) for value in probabilities.tolist()],
            rate=[float(value) for value in self.rate.tolist()],
        )

    def health(self) -> str:
        if self.steps == 0:
            return "ok"
        mean = float(self.rate.mean())
        if mean < 1e-4:
            return "silent"
        if mean > 0.99:
            return "saturated"
        return "ok"

    def reset_readout_slot(self, slot: int) -> None:
        """Reset a slot's 4 readout rows and the short-term neural state.

        Called on slot rotation so a new object cannot inherit the previous
        object's learned preference (section 5). The global reservoir is
        cleared; V1 accepts losing short-term memory on rotation.
        """
        start = int(slot) * N_ACTIONS
        end = start + N_ACTIONS
        self.w_out[start:end] = 0.0
        self.b_out[start:end] = 0.0
        self.mem.zero_()
        self.spk.zero_()
        self.rate.zero_()

    # --- serialisation ---------------------------------------------------

    def readout_rate_bytes(self) -> bytes:
        return struct.pack(f"<{N_NEURONS}f", *[float(v) for v in self.rate.tolist()])

    def export_state(self) -> dict[str, list[float]]:
        return {
            "mem": [float(v) for v in self.mem.tolist()],
            "spk": [float(v) for v in self.spk.tolist()],
            "rate": [float(v) for v in self.rate.tolist()],
            "w_out": [float(v) for v in self.w_out.flatten().tolist()],
            "b_out": [float(v) for v in self.b_out.tolist()],
        }

    def clone(self) -> "SnnPolicy":
        """Return a state copy without advancing the real network."""
        clone = SnnPolicy.__new__(SnnPolicy)
        clone._torch = self._torch
        clone.temperature = self.temperature
        clone.threshold = self.threshold
        clone._sampler = self._clone_generator(self._sampler)
        clone.beta = self.beta.clone()
        clone.w_in = self.w_in.clone()
        clone.w_rec = self.w_rec.clone()
        clone.w_out = self.w_out.clone()
        clone.b_out = self.b_out.clone()
        clone.mem = self.mem.clone()
        clone.spk = self.spk.clone()
        clone.rate = self.rate.clone()
        clone.steps = self.steps
        return clone

    def _clone_generator(self, generator):
        state = generator.get_state()
        clone = self._torch.Generator()
        clone.set_state(state)
        return clone


def _scale_spectral_radius(torch, weight, radius: float):
    eigenvalues = torch.linalg.eigvals(weight.to(torch.float32))
    current = float(eigenvalues.abs().max())
    if current > 0:
        weight = weight * (radius / current)
    return weight


__all__ = [
    "BETA_GROUPS",
    "DecisionResult",
    "FEATURE_DIM",
    "N_ACTIONS",
    "N_NEURONS",
    "N_SLOTS",
    "OrganismDependencyError",
    "READOUT_OUTPUTS",
    "SnnPolicy",
    "WAIT_INDEX",
    "dependencies_available",
    "ensure_available",
    "lif_step",
]
