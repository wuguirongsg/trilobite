"""J7 checks for leakage, causal prefixes, gradients and permutation behavior."""

from copy import deepcopy
import random
import unittest
from unittest.mock import patch

import torch

import arity_worlds
from arity_models import ArityCircuit
import attention_worlds
from attention_models import AttentionCircuit, build
import attention_run
from evidence_review import reference, validate_data
import evidence_worlds as worlds
from paired_worlds import paired


class AttentionTests(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        self.worlds = arity_worlds.split(710031, 8, [2, 3], [2], [2, 3], False, 'unit')
        self.variants = ('max16_mixed', 'max18_mixed', 'softmax_mixed', 'sigmoid_mixed')

    def test_parameter_counts_and_shared_initialization(self):
        models = []
        for v in self.variants:
            torch.manual_seed(0); models.append(build(v))
        self.assertEqual([sum(p.numel() for p in m.parameters()) for m in models], [2596, 3208, 3176, 3176])
        for k, value in models[0].state_dict().items():
            torch.testing.assert_close(value, models[2].state_dict()[k], rtol=0, atol=0)
        for k, value in models[2].state_dict().items():
            torch.testing.assert_close(value, models[3].state_dict()[k], rtol=0, atol=0)

    def test_max_reimplementation_matches_original_forward(self):
        torch.manual_seed(0); a = ArityCircuit('max')
        b = AttentionCircuit('max'); b.load_state_dict(a.state_dict())
        for phase in range(3):
            inputs = worlds.collate(self.worlds[:3], phase)[0]
            for mode in ('none', 'no_messages', 'untyped', 'untyped_gates'):
                torch.testing.assert_close(a(inputs, mode), b(inputs, mode), rtol=0, atol=0)

    def test_shared_learned_q_k_and_relations_receive_gradients(self):
        inputs, labels, _, _ = worlds.collate(self.worlds[:4], 2)
        for v in self.variants:
            model = build(v)
            logits = model(inputs)
            torch.nn.functional.cross_entropy(logits.reshape(-1, 4), labels.reshape(-1)).backward()
            self.assertTrue(all(p.grad is not None and torch.isfinite(p.grad).all() for p in model.parameters()))
            self.assertGreater(float(model.relations.grad.abs().sum()), 0.)
            if v.startswith(('softmax', 'sigmoid')):
                self.assertGreater(float(model.query.weight.grad.abs().sum()), 0.)
                self.assertGreater(float(model.key.weight.grad.abs().sum()), 0.)

    def test_all_outputs_ignore_truth_target_memory_degree_and_ids(self):
        w = self.worlds[0]; changed = deepcopy(w)
        changed.labels = [[99] * w.n for _ in w.labels]; changed.target = changed.memory = 0
        changed.uid = 'different-name'
        original = worlds.collate([w], 1)[0]; altered = worlds.collate([changed], 1)[0]
        altered['degree'] = altered['degree'] * 999 + 999
        for v in self.variants:
            model = build(v)
            torch.testing.assert_close(model(original), model(altered), rtol=0, atol=0)

    def test_future_corrections_do_not_leak(self):
        w = self.worlds[0]; changed = deepcopy(w)
        changed.events[w.query_times[0]:] = [[w.memory, 3]] * (len(w.events) - w.query_times[0])
        for v in self.variants:
            model = build(v)
            torch.testing.assert_close(model(worlds.collate([w], 0)[0]),
                                       model(worlds.collate([changed], 0)[0]), rtol=0, atol=0)

    def test_node_and_edge_permutation_equivariance(self):
        w = self.worlds[0]; rng = random.Random(731)
        ids = list(range(w.n)); rng.shuffle(ids)
        changed = worlds.renamed(w, ids, rng)
        for v in self.variants:
            model = build(v)
            for phase in range(3):
                a = model(worlds.collate([w], phase)[0])
                b = model(worlds.collate([changed], phase)[0])[:, ids]
                torch.testing.assert_close(a, b, rtol=1e-5, atol=1e-6)

    def test_batching_does_not_connect_independent_worlds(self):
        for v in self.variants:
            model = build(v)
            joined = model(worlds.collate(self.worlds[:2], 1)[0])
            single = torch.cat([model(worlds.collate([w], 1)[0]) for w in self.worlds[:2]])
            torch.testing.assert_close(joined, single, rtol=1e-5, atol=1e-6)

    def test_softmax_and_independent_gates_use_finite_local_neighborhoods(self):
        messages = torch.tensor([[1.] * 16, [0.] * 16])
        h, ops = torch.zeros(3, 16), torch.zeros(3, 4)
        dst, rel = torch.tensor([0, 0]), torch.tensor([0, 1])
        for kind in ('softmax', 'sigmoid'):
            model = AttentionCircuit(kind)
            output = model.aggregate(messages, h, ops, dst, rel, uniform=True)
            torch.testing.assert_close(output[0], torch.full((16,), .5))
            torch.testing.assert_close(output[1:], torch.zeros(2, 16))
            empty = model.aggregate(messages[:0], h, ops, dst[:0], rel[:0])
            self.assertTrue(torch.equal(empty, torch.zeros_like(h)))
        model = AttentionCircuit('softmax')
        a = model.aggregate(messages[:1], h, ops, dst[:1], rel[:1], uniform=True)
        b = model.aggregate(messages, h, ops, dst, rel, uniform=True)
        self.assertFalse(torch.equal(a, b))

    def test_duplicate_invariance_is_only_assumed_for_max(self):
        w = self.worlds[0]; members = paired(w, 710032)
        for v in self.variants[:2]:
            model = build(v)
            a = model(worlds.collate([members['base']], 2)[0])
            for kind in ('duplicate1', 'duplicate2'):
                b = model(worlds.collate([members[kind]], 2)[0])
                torch.testing.assert_close(a, b, rtol=0, atol=0)

    def test_development_generates_only_train_dev_with_mixed_coverage(self):
        cfg = {'train_seed': 710033, 'dev_seed': 710034, 'train_count': 8, 'dev_count': 8}
        with patch.object(attention_worlds, 'split', wraps=attention_worlds.split) as tracked:
            groups = attention_worlds.data(cfg, False)
            self.assertEqual(tracked.call_count, 2)
        self.assertEqual(set(groups), {'train_mixed', 'dev_mixed'})
        for values in groups.values():
            self.assertEqual({sum(b == i for _, b, _ in w.edges)
                              for w in values for i, op in enumerate(w.ops) if op}, {2, 3})
            for w in values:
                self.assertFalse(worlds.held(w))
                for phase, tick in enumerate(w.query_times):
                    self.assertEqual(reference(w, tick), w.labels[phase])

    def test_larger_sampling_cap_preserves_j6_worlds_when_old_sampler_succeeds(self):
        arguments = (710035, 8, [2, 3], [2, 4], [2, 3], False, 'cap_check')
        old = arity_worlds.split(*arguments)
        new = attention_worlds.split(*arguments)
        self.assertEqual(worlds.fingerprint(old), worlds.fingerprint(new))

    def test_integrity_rejects_source_and_actual_event_changes(self):
        with self.assertRaises(ValueError):
            attention_run.validate_sources({'source_sha256': {'attention_models.py': '0' * 64}}, False)
        data = {'train_mixed': self.worlds}
        meta = {'data_sha256': {'train_mixed': worlds.fingerprint(self.worlds)}}
        bad = deepcopy(data); bad['train_mixed'][0].events[0][1] = 3
        with self.assertRaises(ValueError):
            validate_data(meta, bad)


if __name__ == '__main__':
    unittest.main()
