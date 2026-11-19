"""Targeted task/input/gradient checks before follow-up confirmation."""

import unittest
import torch

from followup import build
from followup_models import ControlledGraph, FACTORS, MatchedActivity, MemoryGraph
from models import collate, GraphNetwork
import temporal_worlds as temporal
import worlds
from memory_stress import make_stress


class FollowupTests(unittest.TestCase):
    def test_late_revision_prefix_and_truth(self):
        before, after = make_stress(124, 30)
        self.assertTrue(any(a.label != b.label for a, b in zip(before, after)))
        for a, b in zip(before, after):
            self.assertEqual(a.events, b.events[:len(a.events)])
            self.assertEqual(temporal.oracle(a), a.label)
            self.assertEqual(temporal.oracle(b), b.label)

    def test_same_backward_different_forward(self):
        a = torch.tensor([-.3, .1], requires_grad=True)
        b = a.detach().clone().requires_grad_()
        x = MatchedActivity.apply(a, True)
        y = MatchedActivity.apply(b, False)
        self.assertTrue(set(x.tolist()) <= {0, 1})
        self.assertFalse(torch.equal(x, y))
        x.sum().backward()
        y.sum().backward()
        torch.testing.assert_close(a.grad, b.grad)

    def test_factor_initialization_matches_old_core(self):
        batch = collate(worlds.make_split(51, 6, [2, 3], False, 'test'))
        torch.manual_seed(4)
        old = GraphNetwork('lif').eval()
        torch.manual_seed(4)
        new = ControlledGraph('spike_mem').eval()
        with torch.no_grad():
            torch.testing.assert_close(old(batch)[0], new(batch)[0])
        self.assertEqual(sum(p.numel() for p in new.parameters()), 915)

    def test_temporal_balancing_and_oracle(self):
        episodes = temporal.make_episodes(1, 60, [3, 6], 4, 'test')
        for label in range(3):
            for gap in [3, 6]:
                self.assertEqual(sum(e.label == label and e.gap == gap for e in episodes), 10)
        self.assertTrue(all(temporal.oracle(e) == e.label for e in episodes))
        self.assertTrue(all(temporal.exact_register(e) == e.label for e in episodes))

    def test_counterfactual_same_suffix_opposite_truth(self):
        for e in temporal.make_episodes(2, 30, [3, 6], 4, 'test'):
            if not e.label:
                continue
            changed = temporal.changed_last(e)
            self.assertNotEqual(e.label, changed.label)
            self.assertEqual(e.events[-e.gap:], changed.events[-e.gap:])
            self.assertEqual(sum(a != b for a, b in zip(e.events, changed.events)), 1)

    def test_labels_and_gap_not_model_inputs(self):
        e = temporal.make_episodes(3, 3, [3], 4, 'test')[0]
        before = temporal.collate([e])
        e.label = 99
        e.gap = 999
        after = temporal.collate([e])
        for k in before:
            self.assertTrue(torch.equal(before[k], after[k]))

    def test_silence_is_zero_and_not_stored_as_log_record(self):
        e = temporal.Episode('silence', 4, [[0, 1]] + [[-1, -1]] * 24, 0, 24, 2)
        self.assertEqual(float(temporal.collate([e])['events'][:, 1:].sum()), 0)
        self.assertEqual(temporal.bounded_log(e, 1), 2)
        self.assertEqual(temporal.oracle(temporal.renamed(e, 21)), 2)

    def test_memory_renaming_and_reset(self):
        episodes = temporal.make_episodes(4, 12, [3, 6], 4, 'test')
        renamed = [temporal.renamed(e, i) for i, e in enumerate(episodes)]
        for variant in [*FACTORS, 'gru']:
            torch.manual_seed(1)
            model = build('e2a', variant, {'width': 12}).eval()
            with torch.no_grad():
                a = model(temporal.collate(episodes))[0]
                b = model(temporal.collate(renamed))[0]
                reset = model(temporal.collate(episodes), 'reset_at_query')[0]
            torch.testing.assert_close(a, b)
            torch.testing.assert_close(reset, reset[:1].expand_as(reset))

    def test_temporal_internal_weights_receive_gradient(self):
        episodes = temporal.make_episodes(5, 12, [3, 6], 4, 'test')
        for variant in FACTORS:
            model = MemoryGraph(variant)
            # Excite a known recurrent path: random spiking initializations can
            # legitimately emit no spikes and have zero recurrent-edge gradient.
            # This checks gradient plumbing, not random-seed trainability.
            with torch.no_grad():
                model.encoder.fill_(1.2)
                model.observation_edge.copy_(torch.eye(12) * 1.2)
                model.recurrent_edge.copy_(torch.eye(12) * 1.2)
            logits, _ = model(temporal.collate(episodes))
            torch.nn.functional.cross_entropy(logits, torch.tensor([e.label for e in episodes])).backward()
            self.assertIsNotNone(model.recurrent_edge.grad)
            self.assertGreater(float(model.recurrent_edge.grad.abs().sum()), 0)


if __name__ == '__main__':
    torch.set_num_threads(1)
    unittest.main()
