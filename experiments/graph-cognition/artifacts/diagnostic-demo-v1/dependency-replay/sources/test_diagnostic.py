"""Meaningful boundary tests for new probes and a real metadata adapter."""

from copy import deepcopy
import random
import unittest

from packaging.markers import default_environment
import torch

from dependency_demo import compile_world, evaluate_package, exact_status
from diagnostic_run import BASE, model_from, node_depths, observe
import diagnostic_worlds as tasks
from evidence_worlds import collate


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        self.tables, self.corrected = tasks.rules(7310001)

    def test_structural_selection(self):
        ops = [0, 0, 1, 1, 1, 1]
        edges = [[0, 2, 0], [1, 2, 1], [2, 3, 0], [0, 4, 0], [4, 5, 1], [3, 5, 0]]
        for pattern in tasks.PATTERNS:
            selected = tasks.select_edges(edges, ops, list(range(len(edges))), pattern, random.Random(32))
            self.assertIsNotNone(selected, pattern)
            if pattern.startswith('old_'):
                self.assertNotEqual(ops[edges[selected[0]][0]], 0)
            else:
                a, b, _ = edges[selected[0]]; c, d, _ = edges[selected[1]]
                reach = {i: {i} for i in range(6)}
                for x, y, _ in edges:
                    reach[y] |= reach[x]
                if pattern == 'A_B': self.assertIn(b, reach[c])
                if pattern == 'B_A': self.assertIn(d, reach[a])
                if pattern == 'parallel':
                    self.assertNotIn(b, reach[c]); self.assertNotIn(d, reach[a]); self.assertNotEqual(b, d)
                if pattern == 'same_gate': self.assertEqual(b, d)

    def test_all_probe_patterns_dual_truth_and_revision(self):
        for i, pattern in enumerate(tasks.PATTERNS):
            for depth in (2, 4):
                values = tasks.split(9510001 + i * 10 + depth, 8, [depth], tasks.PATTERNS[pattern],
                    self.tables, 'unit', secondary_tables=self.corrected, pattern=pattern)
                self.assertEqual(len(values), 8)
                for world in values:
                    self.assertLessEqual(max(node_depths(world).values()), depth)
                    for tables in (self.tables, self.corrected):
                        revised = tasks.relabel(world, tables)
                        for phase, tick in enumerate(world.query_times):
                            self.assertEqual(revised.labels[phase], tasks.reference(revised, tick, tables))

    def test_observation_is_exact_and_labels_not_model_inputs(self):
        values = tasks.split(9520001, 8, [2], [2, 3], self.tables, 'unit', pattern='A_B')
        model = model_from(BASE / 'relation_all-0-stage3.pt', 0)
        before = {k: v.clone() for k, v in model.state_dict().items()}
        inputs, _, _, _ = collate(values, 0)
        output, frames, q, k = observe(model, inputs)
        changed = deepcopy(values)
        for world in changed: world.labels = [[(v + 1) % 4 for v in p] for p in world.labels]
        other, _, _, _ = collate(changed, 0)
        self.assertTrue(all(torch.equal(v, other[name]) if torch.is_tensor(v) else v == other[name]
                            for name, v in inputs.items()))
        self.assertEqual(len(frames), inputs['events'].shape[1]); self.assertEqual(len(q), len(k))
        self.assertEqual(output.shape, (8, 48, 4))
        self.assertTrue(all(torch.equal(v, before[name]) for name, v in model.state_dict().items()))
        self.assertTrue(all(not p.requires_grad for p in model.parameters()))

    def test_metadata_constraints_markers_and_unsupported(self):
        snapshot = {'python': '3.11.9', 'marker_environment': {**default_environment(), 'python_version': '3.11'}}
        package = {'name': 'root', 'version': '1', 'requires_python': '>=3.10',
            'requirements': ['rich>=10.14,<14', 'missing>=1', 'skip; python_version < "3.0"',
                             'remote @ https://example.invalid/pkg.whl', 'extra[feature]>=1', '%%%'],
            'installed_versions': {'rich': '15.0.0', 'extra': '1'}}
        facts = evaluate_package(package, snapshot)
        self.assertEqual([x['state'] for x in facts], [1, 1, 2, 2, 0, 0, 0])
        self.assertEqual(exact_status([x['state'] for x in facts]), 2)
        package['version'] = None
        self.assertEqual(evaluate_package(package, snapshot)[0]['state'], 2)

    def test_adapter_all_states_and_hypothetical_retraction(self):
        for states in ([1, 1], [1, 0, 1], [1, 2], [3, 1], [3, 0], [1] * 24):
            world, truth = compile_world('unit', [{'state': s} for s in states])
            self.assertEqual(truth[0], exact_status(states)); self.assertEqual(truth[0], truth[2])
            withdrawn = list(states); withdrawn[world.memory] = 0
            self.assertEqual(truth[1], exact_status(withdrawn)); self.assertEqual(world.n, 48)
            self.assertTrue(all(rel == 0 for _, _, rel in world.edges))
        for count in (1, 25):
            with self.assertRaises(ValueError): compile_world('unit', [{'state': 1}] * count)

    def test_cycles_rejected(self):
        world, _ = compile_world('unit', [{'state': 1}, {'state': 1}])
        world.ops[0] = 1; world.edges.append([world.target, 0, 0])
        with self.assertRaises(ValueError): node_depths(world)


if __name__ == '__main__':
    unittest.main()
