"""E3a tests for feedback causality, finite memory and parameter isolation."""

from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import torch

from attention_models import AttentionCircuit
import evidence_worlds as worlds
import continual_worlds as tasks
from continual_models import ContinualCircuit
from continual_memory import FeedbackMemory, case, collate, decode, key, stream
from continual_train import optimizer_for, train_chunk, learning_state, restore_learning, tensor_tree_equal
from continual_reference import RuleReference

ROOT = Path(__file__).resolve().parent


class ContinualTests(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        self.base = torch.load(ROOT / 'artifacts/attention-v1/softmax_mixed-0.pt', weights_only=True)['state']
        self.tables, self.corrected = tasks.rules(7310001)
        self.worlds = tasks.split(7390101, 8, [2, 3], [2], self.tables, 'unit/A')
        self.config = {'learning_rate': .003, 'steps_per_feedback_batch': 1}

    def test_novel_rules_are_not_pretraining_relations_and_never_create_evidence_from_zero(self):
        for table in tasks.RULE_POOL:
            self.assertNotIn(table, [(0, 1, 2, 3), (0, 2, 1, 3)])
            self.assertEqual(table[0], 0)
        self.assertNotEqual(self.tables[2], self.corrected[2])
        self.assertEqual(self.tables[3], self.corrected[3])
        self.assertEqual(self.tables[4], self.corrected[4])

    def test_independent_truth_and_required_new_predicate_sensitivity(self):
        affected = 0
        for w in self.worlds:
            for phase, tick in enumerate(w.query_times):
                self.assertEqual(w.labels[phase], tasks.reference(w, tick, self.tables))
            altered = dict(self.tables); altered[2] = altered[0]
            affected += tasks.oracle(w, w.query_times[0], altered)[w.target] != w.labels[0][w.target]
        self.assertGreaterEqual(affected, len(self.worlds) // 2)

    def test_development_does_not_construct_new_confirmation_groups(self):
        cfg = {'rule_seed': 7310001, 'train_seed': 7390201, 'dev_seed': 7390301,
               'train_count': 8, 'dev_count': 8}
        with patch.object(tasks, 'split', wraps=tasks.split) as calls:
            data = tasks.data(cfg, False)
            self.assertEqual(calls.call_count, 8)
        self.assertEqual(set(data), {a + '/' + b for a in ('train', 'dev') for b in ('A', 'B', 'C', 'A2')})

    def test_cross_rule_and_revision_diagnostic_worlds_really_need_the_changed_rules(self):
        for predicates in ([2, 3], [3, 4], [4, 2]):
            values = tasks.split(7390450 + sum(predicates), 8, [2, 3], predicates, self.tables, 'unit/cross')
            joint = 0
            for w in values:
                changed = []
                for predicate in predicates:
                    table = dict(self.tables); table[predicate] = table[0]
                    changed.append(tasks.oracle(w, w.query_times[0], table)[w.target] != w.labels[0][w.target])
                joint += all(changed)
            self.assertGreaterEqual(joint, 4)
        values = tasks.split(7390460, 8, [2, 3], [2], self.tables, 'unit/revision', self.corrected)
        revised = [tasks.relabel(w, self.corrected) for w in values]
        self.assertGreaterEqual(sum(a.labels[0][a.target] != b.labels[0][b.target] for a, b in zip(values, revised)), 4)
        self.assertTrue(all(a.edges == b.edges and a.events == b.events for a, b in zip(values, revised)))

    def test_feedback_strips_future_events_and_intermediate_oracle_information(self):
        w = self.worlds[0]; altered = deepcopy(w)
        for labels in altered.labels:
            for node in range(w.n):
                if node != w.target:
                    labels[node] = 99
        altered.events[w.query_times[0]:] = [[w.memory, 3]] * (len(w.events) - w.query_times[0])
        altered.memory = 47; altered.redundant = not w.redundant
        a, b = case(w, 0, 'A', 1), case(altered, 0, 'A', 1)
        self.assertEqual(a, b)
        self.assertNotIn('labels', a['world'])
        self.assertEqual(len(a['world']['events']), w.query_times[0])

    def test_stream_preserves_query_order_and_distinguishes_answer_from_fact_key(self):
        values = stream(self.worlds, 'A', 1, 42)
        for i in range(0, len(values), 3):
            self.assertEqual([v['phase'] for v in values[i:i + 3]], [0, 1, 2])
        item = values[0]; revised = deepcopy(item); revised['label'] = (item['label'] + 1) % 4
        revised['version'] = 2
        self.assertEqual(key(item), key(revised))

    def test_extended_tables_preserve_old_core_outputs_exactly(self):
        # Relabel a unit graph to use only the pretraining identity/negation tables.
        w = deepcopy(self.worlds[0])
        w.edges = [[a, b, r % 2] for a, b, r in w.edges]
        old = AttentionCircuit('softmax'); old.load_state_dict(self.base)
        new = ContinualCircuit(self.base, 0)
        for phase in range(3):
            inputs = worlds.collate([w], phase)[0]
            torch.testing.assert_close(old(inputs), new(inputs), rtol=0, atol=0)
        self.assertEqual(new.core.relations.shape[0], 2)

    def test_modular_learning_changes_active_bank_and_preserves_unrelated_parameters(self):
        model = ContinualCircuit(self.base, 0)
        before = deepcopy(model.state_dict())
        optimizer = optimizer_for(model, 'modular', self.config, 2)
        memory = FeedbackMemory(16, 1048576, 9)
        current = [case(w, 0, 'A', 1) for w in self.worlds]
        train_chunk(model, optimizer, 'modular', current, memory, self.config)
        after = model.state_dict()
        self.assertFalse(torch.equal(before['new_relations.0'], after['new_relations.0']))
        for name in before:
            if name not in ('new_relations.0', 'new_bias.0'):
                self.assertTrue(torch.equal(before[name], after[name]), name)
        self.assertEqual(sum(p.numel() for p in model.parameters()), 3950)
        self.assertEqual(sum(p.numel() for p in model.parameters() if p.requires_grad), 258)

    def test_prediction_receipt_precedes_feedback_update(self):
        model = ContinualCircuit(self.base, 0)
        optimizer = optimizer_for(model, 'naive', self.config, 2)
        current = [case(w, 0, 'A', 1) for w in self.worlds]
        inputs, labels, target = collate(current)
        with torch.no_grad():
            expected = model(inputs)[torch.arange(len(labels)), target].argmax(1).tolist()
        result = train_chunk(model, optimizer, 'naive', current, FeedbackMemory(16, 1048576, 0), self.config)
        self.assertEqual(result['before'], expected)

    def test_memory_is_bounded_and_correction_discards_stale_labels(self):
        memory = FeedbackMemory(2, 1048576, 7)
        for w in self.worlds:
            for family in ('base', 'A', 'B', 'C'):
                memory.add(case(w, 0, family, 1))
        self.assertEqual(sum(map(len, memory.buckets.values())), 8)
        self.assertEqual(memory.invalidate('A', 2), 2)
        memory.add(case(self.worlds[0], 0, 'A', 2))
        self.assertTrue(all(v['version'] == 2 for v in memory.buckets['A']))
        self.assertEqual(FeedbackMemory.restore(memory.state()).state(), memory.state())
        with self.assertRaises(ValueError):
            FeedbackMemory(2, 1, 0).add(case(self.worlds[0], 0, 'A', 1))

    def test_learning_resume_reproduces_optimizer_memory_and_next_update(self):
        model = ContinualCircuit(self.base, 0)
        optimizer = optimizer_for(model, 'replay', self.config, 2)
        memory = FeedbackMemory(16, 1048576, 5)
        current = [case(w, 0, 'A', 1) for w in self.worlds]
        train_chunk(model, optimizer, 'replay', current, memory, self.config)
        saved = learning_state(model, optimizer, memory, 1, 8)
        train_chunk(model, optimizer, 'replay', current, memory, self.config)
        expected = learning_state(model, optimizer, memory, 1, 16)
        restored = ContinualCircuit(self.base, 0)
        opt, mem = restore_learning(restored, saved, 'replay', self.config, 2)
        train_chunk(restored, opt, 'replay', current, mem, self.config)
        self.assertTrue(tensor_tree_equal(learning_state(restored, opt, mem, 1, 16), expected))

    def test_symbolic_reference_identifies_each_map_without_direct_rule_labels(self):
        for table in tasks.RULE_POOL:
            ref = RuleReference()
            for value in range(4):
                ops = [0] * 48; ops[1] = 3
                w = worlds.EvidenceWorld('unary', 48, ops, [[0, 1, 2]], [0], [[0, value]],
                                         0, 1, [1, 1, 1], [], False)
                w = tasks.relabel(w, {0: (0, 1, 2, 3), 1: (0, 2, 1, 3), 2: table})
                ref.observe(case(w, 0, 'A', 1), 2)
            self.assertEqual(ref.candidates[2], [table])


if __name__ == '__main__':
    unittest.main()
