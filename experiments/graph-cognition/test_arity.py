"""J6 coverage isolation, learned shared computation and invariance controls."""

from copy import deepcopy
import unittest
import torch

import evidence_worlds as worlds
from evidence_review import reference, validate_data
import paired_worlds
import arity_worlds as data
from arity_models import ArityCircuit


class ArityTests(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        self.worlds = data.split(306, 8, [2, 3], [2], [2, 3], False, 'check')

    def test_dual_truth_and_all_node_supervision_excludes_held(self):
        for w in self.worlds:
            self.assertFalse(worlds.held(w))
            for phase, tick in enumerate(w.query_times):
                self.assertEqual(reference(w, tick), w.labels[phase])
                self.assertEqual(worlds.oracle(w, tick), w.labels[phase])
            self.assertEqual(w.labels[0], w.labels[2])

    def test_unseen_arity_five_is_constructible_without_parallel_edges(self):
        for degree in (4, 5):
            examples = data.split(307 + degree, 8, [2, 3], [2], [degree], False, 'wide')
            for w in examples:
                for i, op in enumerate(w.ops):
                    parents = [a for a, b, _ in w.edges if b == i]
                    if op:
                        self.assertEqual(len(parents), degree)
                        self.assertEqual(len(set(parents)), degree)
                for phase, tick in enumerate(w.query_times):
                    self.assertEqual(reference(w, tick), w.labels[phase])

    def test_held_composition_reaches_target_in_novel_graphs(self):
        examples = data.split(310, 8, [4, 5], [2], [5], True, 'held')
        self.assertTrue(all(worlds.target_held(w) for w in examples))

    def test_development_never_constructs_hidden_and_training_coverage_differs(self):
        cfg = {'train_seed': 311, 'dev_seed': 313, 'train_count': 8, 'dev_count': 8}
        groups = data.data(cfg, False)
        self.assertEqual(set(groups), {'train_binary', 'train_mixed', 'dev_binary', 'dev_mixed'})
        degrees = lambda examples: {sum(b == i for _, b, _ in w.edges) for w in examples for i, op in enumerate(w.ops) if op}
        self.assertEqual(degrees(groups['train_binary']), {2})
        self.assertEqual(degrees(groups['train_mixed']), {2, 3})

    def test_identical_parameter_initialization_and_trainable_relation_gradients(self):
        counts = []
        states = []
        inputs, labels, _, _ = worlds.collate(self.worlds[:4], 2)
        for aggregation in ('sum', 'max'):
            torch.manual_seed(0); model = ArityCircuit(aggregation)
            counts.append(sum(p.numel() for p in model.parameters())); states.append(deepcopy(model.state_dict()))
            logits = model(inputs)
            torch.nn.functional.cross_entropy(logits.reshape(-1, 4), labels.reshape(-1)).backward()
            self.assertGreater(float(model.relations.grad.abs().sum()), 0.)
            self.assertTrue(all(p.grad is not None and torch.isfinite(p.grad).all() for p in model.parameters()))
        self.assertEqual(counts[0], counts[1])
        for key in states[0]:
            self.assertTrue(torch.equal(states[0][key], states[1][key]))

    def test_max_exact_duplicate_invariance_without_dedup(self):
        model = ArityCircuit('max')
        for w in self.worlds[:3]:
            pair = paired_worlds.paired(w, 315)
            for phase in range(3):
                a = model(worlds.collate([pair['base']], phase)[0])
                for kind in ('duplicate1', 'duplicate2'):
                    b = model(worlds.collate([pair[kind]], phase)[0])
                    torch.testing.assert_close(a, b, rtol=0, atol=0)

    def test_no_truth_query_or_degree_information_consumed(self):
        model = ArityCircuit('max')
        w = self.worlds[0]; v = deepcopy(w)
        v.labels = [[99] * v.n for _ in v.labels]; v.memory = v.target = 0
        inputs, other = worlds.collate([w], 1)[0], worlds.collate([v], 1)[0]
        other['degree'] = inputs['degree'] * 999 + 999
        torch.testing.assert_close(model(inputs), model(other), rtol=0, atol=0)

    def test_future_retraction_does_not_leak_into_initial_query(self):
        w = self.worlds[0]; v = deepcopy(w)
        v.events[w.query_times[0]:] = [[v.memory, 3]] * (len(v.events) - w.query_times[0])
        for kind in ('sum', 'max'):
            model = ArityCircuit(kind)
            torch.testing.assert_close(model(worlds.collate([w], 0)[0]), model(worlds.collate([v], 0)[0]), rtol=0, atol=0)

    def test_truth_archive_probe_rejects_actual_train_event_mutation(self):
        values = {'train_binary': self.worlds}
        meta = {'data_sha256': {'train_binary': worlds.fingerprint(self.worlds)}}
        validate_data(meta, values)
        bad = deepcopy(values); bad['train_binary'][0].events[0][1] = 3
        with self.assertRaises(ValueError):
            validate_data(meta, bad)


if __name__ == '__main__':
    unittest.main()
