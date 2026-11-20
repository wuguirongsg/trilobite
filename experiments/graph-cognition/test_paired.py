"""J5 semantic controls and fixed-model probe isolation."""

from copy import deepcopy
import itertools
import unittest

import torch
import evidence_worlds as worlds
from evidence_models import EvidenceCircuit
from evidence_review import reference
import paired_worlds as pairs
import paired_run as run
from paired_review import validate


class PairedTests(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        self.world = worlds.make_split(203, 8, [2, 3], [2], 2, False, 'check', mixed=True)[0]
        self.pair = pairs.paired(self.world, 204)

    def test_truth_algebra_for_neutral_and_duplicates_exhaustive(self):
        for op in (1, 2, 3):
            neutral = worlds.BITS[{1: 1, 2: 2, 3: 0}[op]]
            for a, b in itertools.product(worlds.BITS, repeat=2):
                expected = worlds.combine(op, [a, b])
                for extra in ([a], [a, a], [neutral], [neutral, neutral]):
                    self.assertEqual(expected, worlds.combine(op, [a, b] + extra))

    def test_pair_preserves_all_truth_and_same_event_history(self):
        for v in self.pair.values():
            self.assertEqual(v.events, self.pair['base'].events)
            self.assertEqual(v.query_times, self.pair['base'].query_times)
            self.assertEqual(v.labels, self.pair['base'].labels)
            for k, t in enumerate(v.query_times):
                self.assertEqual(reference(v, t), v.labels[k])
        for kind, degree in [('base', 2), ('duplicate1', 3), ('duplicate2', 4), ('neutral1', 3), ('neutral2', 4)]:
            self.assertEqual(sum(b == self.world.target for _, b, _ in self.pair[kind].edges), degree)

    def test_exact_deduplication_restores_inputs_and_outputs(self):
        model = EvidenceCircuit()
        for phase in range(3):
            original = worlds.collate([self.pair['base']], phase)[0]
            for kind in ('duplicate1', 'duplicate2'):
                inputs = worlds.collate([self.pair[kind]], phase)[0]
                dedup = run.prepare(inputs, 'deduplicate')
                for key, value in original.items():
                    if isinstance(value, torch.Tensor):
                        self.assertTrue(torch.equal(value, dedup[key]), key)
                torch.testing.assert_close(model(original), run.Probe(model, 'deduplicate')(inputs), rtol=0, atol=0)

    def test_all_probes_leave_binary_base_unchanged_and_weights_fixed(self):
        model = EvidenceCircuit()
        state = deepcopy(model.state_dict())
        inputs = worlds.collate([self.pair['base']], 2)[0]
        expected = model(inputs)
        for mode in run.MODES:
            torch.testing.assert_close(expected, run.Probe(model, mode)(inputs), rtol=0, atol=0)
            self.assertEqual(len(model.cell._forward_pre_hooks), 0)
            for k, v in state.items():
                self.assertTrue(torch.equal(v, model.state_dict()[k]))

    def test_scale_and_degree_change_only_registered_channels(self):
        model = EvidenceCircuit()
        inputs = worlds.collate([self.pair['neutral2']], 0)[0]
        captured = []
        handle = model.cell.register_forward_pre_hook(lambda module, args: captured.append(args[0].clone()))
        model(inputs); before = torch.stack(captured); captured.clear(); handle.remove()
        # Capture after the probe's transformation with a cell forward hook.
        handle = model.cell.register_forward_hook(lambda module, args, out: captured.append(args[0].clone()))
        run.Probe(model, 'scale_degree')(inputs); after = torch.stack(captured); handle.remove()
        torch.testing.assert_close(before[:, :, :4], after[:, :, :4], rtol=0, atol=0)
        torch.testing.assert_close(before[:, :, 20:24], after[:, :, 20:24], rtol=0, atol=0)
        target = self.world.target
        self.assertTrue(torch.all(after[:, target, 24] == torch.tensor(2 / 3)))
        # On non-target nodes the whole input stays identical: target is terminal.
        other = [i for i in range(self.world.n) if i != target]
        torch.testing.assert_close(before[:, other], after[:, other], rtol=0, atol=0)

    def test_input_isolation_and_integrity_negative_controls(self):
        data = {'g': {k: [v] for k, v in self.pair.items()}}
        meta = {'data_sha256': {'g': {k: worlds.fingerprint(v) for k, v in data['g'].items()}}}
        validate(meta, data)
        for probe in ('event', 'label', 'missing'):
            bad = deepcopy(data)
            if probe == 'event':
                bad['g']['neutral1'][0].events[0][1] = 3
            elif probe == 'label':
                bad['g']['neutral1'][0].labels[0][0] = 99
            else:
                del bad['g']['neutral1']
            with self.assertRaises(ValueError):
                validate(meta, bad)
        v = deepcopy(self.world)
        v.labels = [[99] * v.n for _ in v.labels]; v.memory = v.target = 0
        a, b = worlds.collate([v], 0)[0], worlds.collate([self.world], 0)[0]
        for key in a:
            if isinstance(a[key], torch.Tensor):
                self.assertTrue(torch.equal(a[key], b[key]))

    def test_gate_rejects_invariant_but_incorrect_and_accurate_but_flipping(self):
        limits = {'target_f1': .8, 'memory_f1': .8, 'pair_six_correct': .7, 'conflict_recall': .8,
                  'flip_rate': .01, 'spoiled_given_base_correct': .01, 'unknown_false_support': .05, 'seed_floor': .7}
        c = {k: {'mean': 1., 'min': 1.} for k in ('target_f1', 'memory_f1', 'pair_six_correct', 'conflict_recall')}
        c.update({k: {'mean': 0., 'min': 0.} for k in ('flip_rate', 'spoiled_given_base_correct', 'unknown_false_support')})
        summary = {'probe': {'g': {'neutral1': c}}}
        self.assertTrue(run.gates(summary, limits)['probe']['passes'])
        c['pair_six_correct']['mean'] = .1
        self.assertFalse(run.gates(summary, limits)['probe']['passes'])
        c['pair_six_correct']['mean'] = 1.
        c['flip_rate']['mean'] = .1
        self.assertFalse(run.gates(summary, limits)['probe']['passes'])


if __name__ == '__main__':
    unittest.main()
