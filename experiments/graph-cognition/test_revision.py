"""J2 tests for explicit support, information isolation and appended histories."""

import unittest
import torch

import joint_worlds as worlds
from joint_models import UnifiedGraph
from revision_models import EvidenceGraph
from revision_run import late_worlds, revisions, make_data


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.data = worlds.make_split(84, 16, [2, 3], [2, 4], False, 'check')

    def test_plain_is_exact_old_architecture(self):
        torch.manual_seed(5)
        a = UnifiedGraph()
        torch.manual_seed(5)
        b = EvidenceGraph(False)
        torch.testing.assert_close(a(worlds.collate(self.data)), b(worlds.collate(self.data)), rtol=0, atol=0)

    def test_guard_parameter_budget_and_shared_readout(self):
        m = EvidenceGraph(True)
        self.assertEqual(sum(p.numel() for p in m.parameters()), 1960)
        batch = worlds.collate(self.data)
        batch['target'] = batch['memory']
        out = m(batch)
        torch.testing.assert_close(out[:, 0], out[:, 1])

    def test_no_fact_stays_unknown_despite_readout_bias(self):
        data = [w for w in self.data if not w.memory_label]
        m = EvidenceGraph(True)
        with torch.no_grad():
            m.readout.bias[1:] = 100
        self.assertEqual(m(worlds.collate(data)).argmax(2).tolist(), [[0, 0]] * len(data))

    def test_support_takes_one_hop_per_tick(self):
        m = EvidenceGraph(True)
        w = worlds.StreamGraph('chain', 4, [[0, 1, 0], [1, 2, 0]], [[0, 1], [3, 0], [3, 1]], 0, 2, 2, 0, 2, 2)
        batch = worlds.collate([w])
        batch['lengths'][:] = 2
        self.assertEqual(m(batch).argmax(2)[0, 1].item(), 0)
        self.assertNotEqual(m(worlds.collate([w])).argmax(2)[0, 1].item(), 0)

    def test_first_late_fact_changes_support(self):
        m = EvidenceGraph(True)
        w = next(w for w in self.data if not w.memory_label)
        r = worlds.revise(w, 8)
        self.assertEqual(m(worlds.collate([w])).argmax(2).tolist(), [[0, 0]])
        self.assertTrue(all(v != 0 for v in m(worlds.collate([r])).argmax(2)[0].tolist()))

    def test_future_does_not_change_past_and_rename(self):
        m = EvidenceGraph(True)
        w = self.data[0]
        r = worlds.revise(w, 9)
        batch = worlds.collate([r])
        batch['lengths'][:] = len(w.events)
        torch.testing.assert_close(m(batch), m(worlds.collate([w])))
        torch.testing.assert_close(m(worlds.collate(self.data)), m(worlds.collate([worlds.renamed(w, i) for i, w in enumerate(self.data)])), atol=1e-6, rtol=1e-6)

    def test_messages_and_trainable_relation_gradients(self):
        m = EvidenceGraph(True)
        batch = worlds.collate(self.data)
        out = m(batch)
        blocked = m(batch, 'no_messages')
        torch.testing.assert_close(out[:, 0], blocked[:, 0])
        self.assertTrue(torch.all(blocked[:, 1].argmax(1) == 0))
        labels = torch.tensor([[w.memory_label, w.label] for w in self.data])
        torch.nn.functional.cross_entropy(out.reshape(-1, 4), labels.reshape(-1)).backward()
        self.assertGreater(float(m.relations.grad.abs().sum()), 0)

    def test_labels_and_oracle_metadata_not_inputs(self):
        w = self.data[0]
        a = worlds.collate([w])
        w.memory_label = w.label = w.depth = w.idle = 998
        b = worlds.collate([w])
        for k in a:
            if isinstance(a[k], torch.Tensor):
                self.assertTrue(torch.equal(a[k], b[k]))

    def test_late_and_two_revisions_preserve_truth_and_prefix(self):
        late = late_worlds(self.data)
        a = revisions(late, 92)
        b = revisions(a, 93)
        for w, r, t in zip(late, a, b):
            self.assertEqual(w.events, r.events[:len(w.events)])
            self.assertEqual(r.events, t.events[:len(r.events)])
            for v in (w, r, t):
                self.assertEqual(worlds.oracle(v), (v.memory_label, v.label))

    def test_development_never_constructs_hidden_groups(self):
        cfg = {'train_seed': 81, 'dev_seed': 82, 'train_count': 16, 'dev_count': 16}
        self.assertEqual(set(make_data(cfg, False)), {'train', 'dev'})

    def test_gate_includes_worst_seed_and_first_fact(self):
        import json
        from revision_run import ROOT
        from revision_evidence import gates
        thresholds = json.loads((ROOT / 'protocol-revision.json').read_text())['gates']
        metrics = ['memory_f1', 'reasoning_f1', 'known_both_correct', 'revision_four_correct', 'first_fact_after_both']
        values = {k: {'mean': 1., 'per_seed': [1.] * 5} for k in metrics}
        values['unknown_false_definite'] = {'mean': 0., 'per_seed': [0.] * 5}
        summary = {'candidate': {'group': values}}
        self.assertTrue(gates(summary, thresholds)['candidate']['passes'])
        values['revision_four_correct']['per_seed'][0] = .69
        self.assertFalse(gates(summary, thresholds)['candidate']['passes'])
        values['revision_four_correct']['per_seed'][0] = 1.
        values['first_fact_after_both']['mean'] = .79
        self.assertFalse(gates(summary, thresholds)['candidate']['passes'])


if __name__ == '__main__':
    unittest.main()
