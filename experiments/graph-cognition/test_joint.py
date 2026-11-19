"""Joint task oracle, input isolation and shared-cell checks."""

import unittest
import torch

from joint_models import UnifiedGraph
from joint_run import metrics
import joint_worlds as worlds


class JointTests(unittest.TestCase):
    def test_oracle_balance_and_reproducibility(self):
        data = worlds.make_split(8, 64, [2, 3], [2, 4], False, 'check')
        self.assertEqual([sum(w.label == c for w in data) for c in range(4)], [16] * 4)
        self.assertTrue(all(worlds.oracle(w) == (w.memory_label, w.label) for w in data))
        self.assertEqual(worlds.fingerprint(data), worlds.fingerprint(worlds.make_split(8, 64, [2, 3], [2, 4], False, 'check')))

    def test_ambiguous_graph_rejected(self):
        w = worlds.StreamGraph('ambiguous', 3, [[0, 2, 0], [1, 2, 0]], [[0, 0], [1, 1]], 0, 2, 1, 1, 1, 1)
        with self.assertRaises(ValueError):
            worlds.oracle(w)

    def test_revision_preserves_prefix_and_changes_both_answers(self):
        for w in worlds.make_split(9, 16, [2, 3], [2, 4], False, 'check'):
            r = worlds.revise(w, 16)
            self.assertEqual(w.events, r.events[:len(w.events)])
            self.assertNotEqual(w.memory_label, r.memory_label)
            self.assertNotEqual(w.label, r.label)
            self.assertEqual(worlds.oracle(r), (r.memory_label, r.label))

    def test_metadata_not_in_input(self):
        w = worlds.make_split(10, 4, [2], [2], False, 'check')[0]
        before = worlds.collate([w])
        w.memory_label = w.label = 99
        w.depth = w.idle = 999
        after = worlds.collate([w])
        for k in before:
            if isinstance(before[k], torch.Tensor):
                self.assertTrue(torch.equal(before[k], after[k]))
            else:
                self.assertEqual(before[k], after[k])

    def test_same_cell_readout_and_parameter_counts(self):
        data = worlds.make_split(11, 4, [2], [2], False, 'check')
        inputs = worlds.collate(data)
        inputs['target'] = inputs['memory']
        for voltage, expected in [(False, 1960), (True, 1908)]:
            torch.manual_seed(0)
            model = UnifiedGraph(voltage)
            logits = model(inputs)
            torch.testing.assert_close(logits[:, 0], logits[:, 1])
            self.assertEqual(sum(p.numel() for p in model.parameters()), expected)

    def test_renaming_and_message_isolation(self):
        data = worlds.make_split(12, 8, [2, 3], [2], False, 'check')
        renamed = [worlds.renamed(w, i) for i, w in enumerate(data)]
        for voltage in (False, True):
            model = UnifiedGraph(voltage)
            with torch.no_grad():
                a = model(worlds.collate(data))
                b = model(worlds.collate(renamed))
                no_messages = model(worlds.collate(data), 'no_messages')
            torch.testing.assert_close(a, b, atol=1e-6, rtol=1e-6)
            torch.testing.assert_close(a[:, 0], no_messages[:, 0])

    def test_future_revision_cannot_affect_earlier_query(self):
        w = worlds.make_split(13, 4, [2], [2], False, 'check')[0]
        r = worlds.revise(w, 14)
        full = worlds.collate([r])
        full['lengths'][:] = len(w.events)
        for voltage in (False, True):
            model = UnifiedGraph(voltage)
            with torch.no_grad():
                a = model(worlds.collate([w]))
                b = model(full)
            torch.testing.assert_close(a, b)

    def test_memory_only_has_no_relation_gradient(self):
        data = worlds.make_split(14, 8, [2, 3], [2], False, 'check')
        model = UnifiedGraph()
        logits = model(worlds.collate(data))
        loss = torch.nn.functional.cross_entropy(logits[:, 0], torch.tensor([w.memory_label for w in data]))
        loss.backward()
        self.assertEqual(float(model.relations.grad.abs().sum()), 0)

    def test_joint_loss_updates_relations(self):
        data = worlds.make_split(15, 8, [2, 3], [2], False, 'check')
        for voltage in (False, True):
            model = UnifiedGraph(voltage)
            logits = model(worlds.collate(data))
            labels = torch.tensor([[w.memory_label, w.label] for w in data])
            torch.nn.functional.cross_entropy(logits.reshape(-1, 4), labels.reshape(-1)).backward()
            self.assertGreater(float(model.relations.grad.abs().sum()), 0)

    def test_fixed_label_metric(self):
        self.assertEqual(metrics([0, 1, 2, 3], [0, 1, 2, 3])['macro_f1'], 1)
        self.assertAlmostEqual(metrics([0, 1, 2, 3], [0, 0, 0, 0])['macro_f1'], .1)


if __name__ == '__main__':
    torch.set_num_threads(1)
    unittest.main()
