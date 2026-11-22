"""E3c-D new development probes; structural selection uses no neural scores."""

import random
import evidence_worlds as w
from retention_worlds import oracle, reference, relabel, rules

PATTERNS = {'old_A': [2], 'old_B': [3], 'A_B': [2, 3], 'B_A': [2, 3],
            'parallel': [2, 3], 'same_gate': [2, 3]}


def select_edges(edges, ops, eligible, pattern, rng):
    if pattern in ('old_A', 'old_B'):
        values = [i for i in eligible if ops[edges[i][0]] != 0]
        return [rng.choice(values)] if values else None
    parents = {}
    for a, b, _ in edges:
        parents.setdefault(b, set()).add(a)
    def upstream(a, b):
        seen, pending = set(), [b]
        while pending:
            n = pending.pop()
            if n == a:
                return True
            if n not in seen:
                seen.add(n); pending.extend(parents.get(n, ()))
        return False
    for _ in range(128):
        i, j = rng.sample(eligible, 2)
        a, b, _ = edges[i]; c, d, _ = edges[j]
        forward, backward = upstream(b, c), upstream(d, a)
        good = {'A_B': forward, 'B_A': backward,
                'parallel': not forward and not backward and b != d,
                'same_gate': b == d}[pattern]
        if good:
            return [i, j]
    return None


def split(seed, count, depths, predicates, tables, name, contrast=None, secondary_tables=None, pattern=None):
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
            chosen = select_edges(edges, ops, eligible, pattern, rng)
            if chosen is None:
                continue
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

