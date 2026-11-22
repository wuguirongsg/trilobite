"""E3b: same rule family, fresh worlds with paired diagnostic coverage."""

from copy import deepcopy
from functools import lru_cache
import random

import evidence_worlds as w

# Each candidate is a genuine non-identity/non-negation four-state operation.
# This hypothesis class is available to the symbolic reference, never to the network.
RULE_POOL = ((0, 1, 0, 1), (0, 0, 2, 2), (0, 2, 0, 2),
             (0, 0, 1, 1), (0, 1, 1, 1), (0, 2, 2, 2))


def rules(seed):
    pool = list(RULE_POOL); random.Random(seed).shuffle(pool)
    original = {0: (0, 1, 2, 3), 1: (0, 2, 1, 3), 2: pool[0], 3: pool[1], 4: pool[2]}
    corrected = dict(original); corrected[2] = pool[3]
    return original, corrected


def oracle(world, tick, tables):
    current = {s: 0 for s in world.sources}
    for node, value in world.events[:tick]:
        if node >= 0:
            current[node] = value
    parents = [[] for _ in range(world.n)]
    for a, b, r in world.edges:
        parents[b].append((a, r))
    answer = {i: current.get(i, 0) for i, op in enumerate(world.ops) if op == 0}
    while len(answer) < world.n:
        progress = False
        for i, op in enumerate(world.ops):
            if i in answer or not all(a in answer for a, _ in parents[i]):
                continue
            values = [w.BITS[tables[r][answer[a]]] for a, r in parents[i]]
            answer[i] = w.BITS.index(w.combine(op, values)); progress = True
        if not progress:
            raise ValueError('Cycle or unsupported gate')
    return [answer[i] for i in range(world.n)]


def reference(world, tick, tables):
    """Backward recursive proof, separately implemented bit operators."""
    facts = {}
    for node, value in world.events[:tick]:
        if node >= 0:
            facts[node] = value
    parents = [[] for _ in range(world.n)]
    for a, b, r in world.edges:
        parents[b].append((a, r))

    @lru_cache(None)
    def visit(node):
        if world.ops[node] == 0:
            return facts.get(node, 0)
        codes = [tables[r][visit(a)] for a, r in parents[node]]
        positive = [c in (1, 3) for c in codes]; negative = [c in (2, 3) for c in codes]
        op = world.ops[node]
        if op == 1:
            p, n = all(positive), any(negative)
        elif op == 2:
            p, n = any(positive), all(negative)
        elif op == 3:
            p, n = any(positive), any(negative)
        else:
            raise ValueError('Bad operator')
        return {(False, False): 0, (True, False): 1, (False, True): 2, (True, True): 3}[p, n]
    return [visit(i) for i in range(world.n)]


def relabel(world, tables):
    result = deepcopy(world)
    result.labels = [oracle(result, t, tables) for t in result.query_times]
    result.redundant = result.labels[0][result.target] == result.labels[1][result.target]
    return result


def split(seed, count, depths, predicates, tables, name, contrast=None, secondary_tables=None):
    rng = random.Random(seed)
    result = []
    for i in range(count):
        # Half the worlds cover all four states; half require each new predicate
        # to affect the query. Some projection rules cannot affect conflict outputs.
        diagnostic = i % 2 == 1
        desired, depth = (i // 2) % 4, depths[(i // 8) % len(depths)]
        for _ in range(50000):
            ops, edges, previous = [0] * 48, [], list(range(6))
            for layer in range(depth):
                nodes = list(range(6 + layer * 4, 10 + layer * 4))
                for node in nodes:
                    parents = rng.sample(previous, rng.choice([2, 3]))
                    allowed = [1, 3] if any(ops[a] == 1 for a in parents) else [1, 2, 3]
                    ops[node] = rng.choice(allowed)
                    edges.extend([a, node, rng.randrange(2)] for a in parents)
                previous = nodes
            values = [rng.randrange(3) for _ in range(6)]
            order = list(range(6)); rng.shuffle(order)
            events = [[s, values[s]] for s in order] + [[-1, 0]] * (depth + 3)
            world = w.EvidenceWorld(f'{name}:{seed}:{i}', 48, ops, edges, list(range(6)), events,
                                    0, rng.choice(previous), [], [], False)
            ancestors = w.ancestors(world)
            eligible = [j for j, (_, b, _) in enumerate(edges) if b in ancestors]
            chosen = rng.sample(eligible, len(predicates))
            for edge, predicate in zip(chosen, predicates):
                edges[edge][2] = predicate
            initial = oracle(world, len(events), tables)
            if not diagnostic and initial[world.target] != desired:
                continue
            # Preserve half balanced worlds. In paired revision groups, one
            # quarter diagnoses revision and another diagnoses the revised rule
            # against identity, avoiding E3a's tiny A2 sensitivity denominator.
            secondary = secondary_tables is not None and i % 4 == 3
            diagnosis_tables = secondary_tables if secondary else tables
            diagnosis_truth = oracle(world, len(events), diagnosis_tables)[world.target] if secondary else initial[world.target]
            necessary = True
            for predicate in predicates:
                counterfactual = dict(diagnosis_tables)
                counterfactual[predicate] = (contrast[predicate] if contrast is not None and not secondary
                                             else diagnosis_tables[0])
                if oracle(world, len(events), counterfactual)[world.target] == diagnosis_truth:
                    necessary = False; break
            if diagnostic and not necessary:
                continue
            candidates = [s for s in ancestors & set(range(6)) if values[s] != 0]
            if not candidates:
                continue
            world.memory = rng.choice(sorted(candidates))
            world.query_times = [len(events)]
            world.events += [[world.memory, 0]] + [[-1, 0]] * (depth + 3)
            world.query_times.append(len(world.events))
            world.events += [[world.memory, values[world.memory]]] + [[-1, 0]] * (depth + 3)
            world.query_times.append(len(world.events))
            world = relabel(world, tables)
            ids = list(range(world.n)); rng.shuffle(ids)
            result.append(w.renamed(world, ids, rng)); break
        else:
            raise RuntimeError(f'No world: {name}/{i}')
    rng.shuffle(result)
    return result


def data(config, confirm):
    original, corrected = rules(config['rule_seed'])
    result = {}
    stages = [('A', [2], original), ('B', [3], original), ('C', [4], original), ('A2', [2], corrected)]
    for j, (name, predicates, table) in enumerate(stages):
        for part, number in [('train', config['train_count']), ('dev', config['dev_count'])]:
            result[part + '/' + name] = split(config[part + '_seed'] + j, number, [2, 3],
                                              predicates, table, part + '/' + name,
                                              original if name == 'A2' else None, corrected if name == 'A2' else None)
    if not confirm:
        return result
    for j, (name, predicates, table) in enumerate(stages[:3]):
        result['test/' + name] = split(config['test_seed'] + j, config['test_count'], [2, 3],
                                       predicates, table, 'test/' + name,
                                       corrected if name == 'A' else None, corrected if name == 'A' else None)
        result['long/' + name] = split(config['long_seed'] + j, config['long_count'], [4],
                                       predicates, table, 'long/' + name,
                                       corrected if name == 'A' else None, corrected if name == 'A' else None)
    result['test/A2'] = [relabel(v, corrected) for v in result['test/A']]
    result['long/A2'] = [relabel(v, corrected) for v in result['long/A']]
    for j, (name, predicates) in enumerate([('AB', [2, 3]), ('BC', [3, 4]), ('CA', [4, 2])]):
        result['cross/' + name] = split(config['cross_seed'] + j, config['cross_count'], [2, 3],
                                        predicates, original, 'cross/' + name, secondary_tables=corrected if 'A' in name else None)
        result['corrected_cross/' + name] = [relabel(v, corrected) for v in result['cross/' + name]]
    return result
