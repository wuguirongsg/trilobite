"""E3b cross-task gradient boundaries, exact resumes and diagnostic coverage."""

from copy import deepcopy
from pathlib import Path
import unittest

import torch

from continual_memory import case
from continual_models import ContinualCircuit
from continual_train import tensor_tree_equal
import retention_worlds as tasks
from retention_memory import FeedbackMemory
from retention_train import MODES, learning_state, optimizer_for, restore_learning, train_chunk

ROOT = Path(__file__).resolve().parent


class RetentionTests(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        self.base = torch.load(ROOT / 'artifacts/attention-v1/softmax_mixed-0.pt', weights_only=True)['state']
        self.tables, self.corrected = tasks.rules(7310001)
        self.worlds = tasks.split(8390101, 8, [2], [2], self.tables, 'unit')
        self.config = {'learning_rate': .003, 'steps_per_feedback_batch': 1}

    def memory(self):
        value = FeedbackMemory(16, 1048576, 0)
        for w in self.worlds[:4]:
            value.add(case(w, 0, 'base', 0))
        return value

    def test_stage_switch_clears_inactive_gradients_and_checkpoints_reject_partial_backward(self):
        model = ContinualCircuit(self.base, 0)
        for p in model.parameters():
            p.grad = torch.ones_like(p) * 100
        optimizer = optimizer_for(model, 'relation_past', self.config, 3)
        self.assertTrue(all(p.grad is None for p in model.parameters()))
        self.assertEqual(sum(p.numel() for p in model.parameters() if p.requires_grad), 258)
        model.new_relations[0].grad = torch.ones_like(model.new_relations[0])
        with self.assertRaises(ValueError):
            learning_state(model, optimizer, self.memory(), 2, 0)

    def test_all_modes_exactly_resume_across_four_stages_at_start_and_midstage(self):
        for mode in MODES:
            model = ContinualCircuit(self.base, 0); memory = self.memory()
            for number, (family, predicate, version) in enumerate(
                    [('A', 2, 1), ('B', 3, 1), ('C', 4, 1), ('A', 2, 2)], 1):
                if version == 2:
                    memory.invalidate(family, version)
                optimizer = optimizer_for(model, mode, self.config, predicate)
                current = [case(w, 0, family, version) for w in self.worlds[:6]]
                for offset in (0, 6):
                    saved = learning_state(model, optimizer, memory, number, offset)
                    receipt = train_chunk(model, optimizer, mode, current, memory, self.config)
                    expected = learning_state(model, optimizer, memory, number, offset + 6)
                    fresh = ContinualCircuit(self.base, 0)
                    opt, mem = restore_learning(fresh, saved, mode, self.config, predicate)
                    self.assertEqual(receipt, train_chunk(fresh, opt, mode, current, mem, self.config))
                    self.assertTrue(tensor_tree_equal(learning_state(fresh, opt, mem, number, offset + 6), expected))
                    self.assertTrue(all(p.grad is None for p in fresh.parameters()))

    def test_past_sampling_is_balanced_excludes_current_and_preserves_population(self):
        a = self.memory(); b = self.memory()
        for family in ('A', 'B', 'C'):
            for w in self.worlds:
                item = case(w, 0, family, 1); a.add(item); b.add(item)
        before = deepcopy(a.state())
        values = a.sample_past(24, 'A')
        self.assertEqual({f: sum(v['family'] == f for v in values) for f in ('base', 'B', 'C')},
                         {'base': 8, 'B': 8, 'C': 8})
        self.assertNotIn('A', {v['family'] for v in values})
        self.assertEqual(a.buckets, before['buckets'])
        self.assertEqual(a.population_rng.getstate(), b.population_rng.getstate())
        b.sample(24)
        for w in self.worlds * 4:
            item = case(w, 0, 'B', 1); a.add(item); b.add(item)
        self.assertEqual(a.buckets, b.buckets)

    def test_corrupted_boundary_rejected_and_restore_does_not_mutate_saved_adam(self):
        model = ContinualCircuit(self.base, 0); memory = self.memory()
        optimizer = optimizer_for(model, 'full_all', self.config, 2)
        current = [case(w, 0, 'A', 1) for w in self.worlds[:6]]
        train_chunk(model, optimizer, 'full_all', current, memory, self.config)
        state = learning_state(model, optimizer, memory, 1, 6); original = deepcopy(state)
        fresh = ContinualCircuit(self.base, 0)
        opt, mem = restore_learning(fresh, state, 'full_all', self.config, 2)
        train_chunk(fresh, opt, 'full_all', current, mem, self.config)
        self.assertTrue(tensor_tree_equal(state, original))
        state['gradient_boundary'] = 'partial'
        with self.assertRaises(ValueError):
            restore_learning(fresh, state, 'full_all', self.config, 2)

    def test_paired_revision_has_independent_identity_and_revision_diagnostics(self):
        for depth in (2, 4):
            values = tasks.split(8390201 + depth, 16, [depth], [2], self.tables, 'unit/paired',
                                 self.corrected, self.corrected)
            affected = revised = 0
            for w in values:
                other = tasks.relabel(w, self.corrected)
                t = w.query_times[0]
                self.assertEqual(tasks.reference(w, t, self.tables), w.labels[0])
                self.assertEqual(tasks.reference(w, t, self.corrected), other.labels[0])
                identity = dict(self.corrected); identity[2] = identity[0]
                affected += tasks.oracle(w, t, identity)[w.target] != other.labels[0][w.target]
                revised += w.labels[0][w.target] != other.labels[0][w.target]
            self.assertGreaterEqual(affected, 4); self.assertGreaterEqual(revised, 4)

    def test_revision_invalidates_all_obsolete_replay_labels(self):
        value = self.memory()
        for w in self.worlds:
            value.add(case(w, 0, 'A', 1))
        self.assertEqual(value.invalidate('A', 2), 8)
        value.add(case(self.worlds[0], 0, 'A', 2))
        self.assertTrue(all(v['version'] == 2 for v in value.buckets['A']))
        self.assertNotIn('A', {v['family'] for v in value.sample_past(24, 'A')})


if __name__ == '__main__':
    unittest.main()
