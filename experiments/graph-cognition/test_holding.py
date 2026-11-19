"""J3: no-event hold, delayed propagation and fair paired histories."""

import unittest
import torch

import joint_worlds as base
import holding_worlds as worlds
from holding_models import HoldingGraph
from revision_models import EvidenceGraph


class HoldingTests(unittest.TestCase):
    def setUp(self):
        self.data = base.make_split(95, 16, [2, 3], [2], False, 'check')

    def test_clock_control_is_exact_prior_guard(self):
        torch.manual_seed(9)
        a = EvidenceGraph(True)
        torch.manual_seed(9)
        b = HoldingGraph(False)
        torch.testing.assert_close(a(worlds.collate(self.data)), b(worlds.collate(self.data)), rtol=0, atol=0)
        self.assertEqual(sum(p.numel() for p in b.parameters()), 1960)

    def test_silent_tick_encodes_zero_observation(self):
        data = [worlds.extend(w, 3, 1, silent=True) for w in self.data]
        batch = worlds.collate(data)
        for i, w in enumerate(data):
            self.assertEqual(float(batch['events'][i, len(w.events)-3:len(w.events)].abs().sum()), 0)
            self.assertEqual(base.oracle(w), (w.memory_label, w.label))

    def test_event_predictions_exact_under_long_silence(self):
        m = HoldingGraph(True)
        held = [worlds.extend(w, 64, i, silent=True) for i, w in enumerate(self.data)]
        a, b = m(worlds.collate(self.data)), m(worlds.collate(held))
        torch.testing.assert_close(a, b, rtol=0, atol=0)

    def test_root_cannot_change_due_to_unrelated_events(self):
        m = HoldingGraph(True)
        held = [worlds.extend(w, 32, i) for i, w in enumerate(self.data)]
        torch.testing.assert_close(m(worlds.collate(self.data)), m(worlds.collate(held)), rtol=0, atol=0)

    def test_future_fact_does_not_leak_into_prefix(self):
        m = HoldingGraph(True)
        after = worlds.revise(self.data, 91)
        batch = worlds.collate(after)
        batch['lengths'] = torch.tensor([len(w.events) for w in self.data])
        torch.testing.assert_close(m(worlds.collate(self.data)), m(batch), rtol=0, atol=0)

    def test_event_node_renaming_and_shared_readout(self):
        m = HoldingGraph(True)
        data = [worlds.extend(w, 3, 1, silent=True) for w in self.data]
        renamed = [worlds.renamed(w, i) for i, w in enumerate(data)]
        torch.testing.assert_close(m(worlds.collate(data)), m(worlds.collate(renamed)), atol=1e-6, rtol=1e-6)
        batch = worlds.collate(data)
        batch['target'] = batch['memory']
        result = m(batch)
        torch.testing.assert_close(result[:, 0], result[:, 1])

    def test_delay_widening_preserves_graph_and_fact_prefix(self):
        wide = worlds.retime(self.data, [2, 4, 12, 24], 1)
        for a, b in zip(self.data, wide):
            self.assertEqual(a.edges, b.edges)
            self.assertEqual(a.events, b.events[:len(a.events)])
            self.assertEqual(base.oracle(a), base.oracle(b))

    def test_revision_changes_both_answers_even_after_silence(self):
        data = []
        for w in self.data:
            v = worlds.extend(w, 8, 1, silent=True)
            v.uid += ':silent'
            data.append(v)
        after = worlds.revise(data, 93)
        twice = worlds.revise(after, 94)
        for a, b, c in zip(data, after, twice):
            self.assertEqual(a.events, b.events[:len(a.events)])
            self.assertEqual(b.events, c.events[:len(b.events)])
            self.assertNotEqual(a.label, b.label)
            self.assertNotEqual(b.label, c.label)
            self.assertEqual(base.oracle(c), (c.memory_label, c.label))

    def test_message_cut_breaks_support_and_relation_gradients_exist(self):
        m = HoldingGraph(True)
        batch = worlds.collate(self.data)
        logits = m(batch)
        cut = m(batch, 'no_messages')
        torch.testing.assert_close(logits[:, 0], cut[:, 0])
        self.assertTrue(torch.all(cut[:, 1].argmax(1) == 0))
        y = torch.tensor([[w.memory_label, w.label] for w in self.data])
        torch.nn.functional.cross_entropy(logits.reshape(-1, 4), y.reshape(-1)).backward()
        self.assertGreater(float(m.relations.grad.abs().sum()), 0)

    def test_no_observation_no_immediate_remote_evidence(self):
        m = HoldingGraph(True)
        w = base.StreamGraph('tick', 3, [[0, 1, 0], [1, 2, 0]], [[0, 1]], 0, 2, 2, 0, 2, 2)
        self.assertEqual(int(m(worlds.collate([w]))[0, 1].argmax()), 0)
        v = worlds.extend(w, 2, 1, silent=True)
        self.assertNotEqual(int(m(worlds.collate([v]))[0, 1].argmax()), 0)

    def test_development_constructs_no_hidden_worlds(self):
        config = {'train_seed': 91, 'dev_seed': 92, 'train_count': 16, 'dev_count': 16, 'revision_seed': 93}
        data, groups = worlds.make_data(config, False)
        self.assertEqual(groups, [])
        self.assertTrue(all(k.startswith(('train_', 'dev_')) for k in data))


    def test_gate_rejects_unstable_second_revision_and_hold(self):
        import json
        from pathlib import Path
        from holding_evidence import gates
        cfg = json.loads(Path(__file__).with_name('protocol-holding.json').read_text())['gates']
        d = {k: {'mean': 1., 'per_seed': [1.] * 5} for k in ['memory_f1', 'reasoning_f1',
             'known_both_correct', 'revision_four_correct', 'first_fact_after_both', 'six_correct']}
        d.update({k: {'mean': 0., 'per_seed': [0.] * 5} for k in ['unknown_false_definite', 'hold_disagreement']})
        summary = {'candidate': {'group': d}}
        self.assertTrue(gates(summary, cfg)['candidate']['passes'])
        d['six_correct']['per_seed'][0] = .69
        self.assertFalse(gates(summary, cfg)['candidate']['passes'])
        d['six_correct']['per_seed'][0] = 1.
        d['hold_disagreement']['per_seed'][0] = .02
        self.assertFalse(gates(summary, cfg)['candidate']['passes'])


if __name__ == '__main__':
    unittest.main()
