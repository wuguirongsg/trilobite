"""Checks for oracle, input isolation, group balance, and model interventions."""

import unittest

import torch

from models import GraphNetwork, collate
from run import metrics
from worlds import World, fingerprint, held, make_split, oracle, renamed


class ExperimentTests(unittest.TestCase):
    def test_oracle_is_order_sensitive(self):
        a = World("a", 3, [[0, 1, 1], [1, 2, 2]], 0, 2, 2, 2)
        b = World("b", 3, [[0, 1, 2], [1, 2, 1]], 0, 2, 2, 1)
        self.assertEqual(oracle(a), 2)
        self.assertEqual(oracle(b), 1)

    def test_oracle_checks_entire_graph(self):
        w = World("ambiguous", 3, [[0, 1, 0], [1, 2, 0], [0, 2, 1]], 0, 2, 2, 0)
        with self.assertRaises(ValueError):
            oracle(w)

    def test_splits_balance_and_reproduce(self):
        a = make_split(5, 60, [2, 3], False, "train")
        self.assertEqual(fingerprint(a), fingerprint(make_split(5, 60, [2, 3], False, "train")))
        self.assertNotEqual(fingerprint(a), fingerprint(make_split(6, 60, [2, 3], False, "train")))
        for depth in (2, 3):
            self.assertEqual([sum(w.label == label and w.depth == depth for w in a) for label in range(3)], [10] * 3)
        self.assertTrue(all(oracle(w) == w.label for w in a))

    def test_held_combinations_and_no_direct_answer(self):
        for novel in (False, True):
            for w in make_split(20, 30, [2, 3], novel, "check"):
                # Reverse-search to target; generated worlds have one query path.
                incoming = {}
                for a, b, r in w.edges:
                    incoming.setdefault(b, []).append((a, r))
                seq = []
                node = w.target
                while node != w.source:
                    a, r = incoming[node][0]
                    self.assertEqual(len(incoming[node]), 1)
                    seq.append(r)
                    node = a
                self.assertEqual(held(list(reversed(seq))), novel)
                self.assertFalse(any(a == w.source and b == w.target for a, b, _ in w.edges))

    def test_renaming_preserves_truth_and_neural_output(self):
        w = make_split(7, 3, [3], False, "check")[0]
        v = renamed(w, 9)
        self.assertEqual(oracle(w), oracle(v))
        for kind in ("continuous", "lif"):
            torch.manual_seed(10)
            m = GraphNetwork(kind).eval()
            with torch.no_grad():
                a = m(collate([w]))[0]
                b = m(collate([v]))[0]
            torch.testing.assert_close(a, b, atol=1e-6, rtol=1e-6)

    def test_labels_and_depth_not_in_model_input(self):
        w = make_split(8, 3, [2], False, "check")[0]
        before = collate([w])
        w.label = (w.label + 1) % 3
        w.depth = 999
        after = collate([w])
        self.assertEqual(before.keys(), after.keys())
        for key in before:
            if isinstance(before[key], torch.Tensor):
                self.assertTrue(torch.equal(before[key], after[key]))
            else:
                self.assertEqual(before[key], after[key])

    def test_no_messages_cannot_see_target_relations(self):
        worlds = make_split(10, 12, [2, 3], False, "check")
        for kind in ("continuous", "lif"):
            model = GraphNetwork(kind).eval()
            with torch.no_grad():
                logits = model(collate(worlds), "no_messages")[0]
            torch.testing.assert_close(logits, logits[:1].expand_as(logits))

    def test_surrogate_updates_internal_weights(self):
        model = GraphNetwork("lif")
        worlds = make_split(12, 12, [2, 3], False, "check")
        logits, _ = model(collate(worlds))
        torch.nn.functional.cross_entropy(logits, torch.tensor([w.label for w in worlds])).backward()
        self.assertGreater(float(model.weight.grad.abs().sum()), 0)
        self.assertTrue(torch.isfinite(model.weight.grad).all())

    def test_macro_f1_known_example(self):
        self.assertEqual(metrics([0, 1, 2], [0, 1, 2])["macro_f1"], 1)
        self.assertAlmostEqual(metrics([0, 1, 2], [0, 0, 0])["macro_f1"], 1 / 6)


if __name__ == "__main__":
    torch.set_num_threads(1)
    unittest.main()
