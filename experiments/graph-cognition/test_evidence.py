"""J4 semantic, withdrawal, input isolation, learning and archive checks."""

import unittest
from copy import deepcopy
import torch
import evidence_worlds as worlds
from evidence_models import EvidenceCircuit
from evidence_review import reference, validate_data


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.data = worlds.make_split(104, 16, [2, 3], [2], 2, False, 'check', mixed=True)

    def test_four_state_algebra_examples(self):
        self.assertEqual(worlds.combine(1, [(0, 0), (0, 1)]), (0, 1))
        self.assertEqual(worlds.combine(2, [(0, 0), (1, 0)]), (1, 0))
        self.assertEqual(worlds.combine(3, [(1, 0), (0, 1)]), (1, 1))

    def test_independent_proof_matches_every_node(self):
        for w in self.data:
            for k, t in enumerate(w.query_times):
                self.assertEqual(reference(w, t), w.labels[k])
                self.assertEqual(worlds.oracle(w, t), w.labels[k])

    def test_balanced_targets_and_restoration(self):
        self.assertEqual([sum(w.labels[0][w.target] == c for w in self.data) for c in range(4)], [4] * 4)
        for w in self.data:
            self.assertEqual(w.labels[0], w.labels[2])
            self.assertEqual(w.labels[1][w.memory], 0)
            if w.labels[0][w.target] != 0:
                self.assertEqual(w.labels[0][w.target] == w.labels[1][w.target], w.redundant)

    def test_never_train_held_operator_pair(self):
        self.assertTrue(all(not worlds.held(w) for w in self.data))
        novel = worlds.make_split(105, 8, [2, 3], [2], 2, True, 'held')
        self.assertTrue(all(worlds.held(w) for w in novel))
        self.assertTrue(all(worlds.target_held(w) for w in novel))

    def test_no_truth_or_query_indices_in_model_inputs(self):
        w = self.data[0]
        inputs = worlds.collate([w], 0)[0]
        v = deepcopy(w)
        v.labels = [[99] * v.n for _ in range(3)]
        v.memory = v.target = 0
        after = worlds.collate([v], 0)[0]
        for k in inputs:
            if isinstance(inputs[k], torch.Tensor):
                self.assertTrue(torch.equal(inputs[k], after[k]))
        self.assertFalse(any(k in inputs for k in ['labels', 'memory', 'target', 'sources']))

    def test_retraction_is_an_event_and_silence_is_zero(self):
        w = self.data[0]
        inputs = worlds.collate([w], 1)[0]
        t = w.query_times[0]
        self.assertEqual(float(inputs['events'][0, t, w.memory, 0]), 1.)
        self.assertEqual(float(inputs['events'][0, t + 1:w.query_times[1]].abs().sum()), 0.)

    def test_shared_parameter_budget_and_relation_learning(self):
        inputs, labels, memory, target = worlds.collate(self.data[:4], 0)
        counts = []
        for cached in [False, True]:
            model = EvidenceCircuit(cached=cached)
            counts.append(sum(p.numel() for p in model.parameters()))
            out = model(inputs)
            torch.nn.functional.cross_entropy(out.reshape(-1, 4), labels.reshape(-1)).backward()
            self.assertGreater(float(model.relations.grad.abs().sum()), 0)
        self.assertEqual(counts[0], counts[1])

    def test_future_evidence_does_not_change_past_query(self):
        w = self.data[0]
        a = worlds.collate([w], 0)[0]
        b = worlds.collate([w], 2)[0]
        b['lengths'][:] = w.query_times[0]
        for cached in [False, True]:
            m = EvidenceCircuit(cached=cached)
            torch.testing.assert_close(m(a), m(b), rtol=0, atol=0)

    def test_node_renaming_preserves_all_outputs(self):
        w = self.data[0]
        ids = list(reversed(range(w.n)))
        v = worlds.renamed(w, ids)
        for cached in [False, True]:
            m = EvidenceCircuit(cached=cached)
            a, b = m(worlds.collate([w], 2)[0]), m(worlds.collate([v], 2)[0])
            torch.testing.assert_close(a[0], b[0, ids], atol=1e-6, rtol=1e-6)

    def test_drop_is_only_a_withdrawal_routing_control(self):
        a = EvidenceCircuit(cached=True, tombstones=True)
        b = EvidenceCircuit(cached=True, tombstones=False)
        b.load_state_dict(a.state_dict())
        before = worlds.collate(self.data[:4], 0)[0]
        torch.testing.assert_close(a(before), b(before), rtol=0, atol=0)
        # Both variants process the withdrawn source's local event.
        after = worlds.collate(self.data[:4], 1)[0]
        x, y = a(after), b(after)
        for i, w in enumerate(self.data[:4]):
            torch.testing.assert_close(x[i, w.memory], y[i, w.memory], rtol=0, atol=0)
        old = b(before)
        for i, w in enumerate(self.data[:4]):
            torch.testing.assert_close(old[i, w.target], y[i, w.target], rtol=0, atol=0)

    def test_archive_probe_rejects_real_hash_and_key_changes(self):
        data = {'train': self.data}
        meta = {'data_sha256': {'train': worlds.fingerprint(self.data)}}
        validate_data(meta, data)
        with self.assertRaises(ValueError):
            validate_data({'data_sha256': {'train': '0' * 64}}, data)
        with self.assertRaises(ValueError):
            validate_data({'data_sha256': {'old_train_key': '0' * 64}}, data)

    def test_development_does_not_construct_hidden_groups(self):
        cfg = {'train_seed': 106, 'dev_seed': 107, 'train_count': 8, 'dev_count': 8}
        self.assertEqual(set(worlds.make_data(cfg, False)), {'train', 'dev'})

    def test_metric_uses_three_memory_classes_and_four_target_classes(self):
        from evidence_run import metric
        self.assertEqual(metric([0, 1, 2], [0, 1, 2], [0, 1, 2])['f1'], 1.)
        self.assertEqual(metric([0, 1, 2], [0, 1, 2], [0, 1, 2, 3])['f1'], .75)

    def test_gate_rejects_missing_subset_and_bad_worst_seed(self):
        import json
        from pathlib import Path
        from evidence_review import gates
        cfg = json.loads(Path(__file__).with_name('protocol-evidence.json').read_text())['gates']
        d = {k: {'mean': 1., 'per_seed': [1.] * 5} for k in ['memory_f1', 'target_f1', 'six_correct',
             'withdraw_changed_accuracy', 'restore_accuracy', 'redundant_accuracy', 'conflict_recall']}
        d['unknown_false_definite'] = {'mean': 0., 'per_seed': [0.] * 5}
        summary = {'candidate': {'group': d}}
        self.assertTrue(gates(summary, cfg)['candidate']['passes'])
        d['six_correct']['per_seed'][0] = .69
        self.assertFalse(gates(summary, cfg)['candidate']['passes'])
        d['six_correct']['per_seed'][0] = 1.
        d['redundant_accuracy'] = None
        self.assertFalse(gates(summary, cfg)['candidate']['passes'])


if __name__ == '__main__':
    unittest.main()
