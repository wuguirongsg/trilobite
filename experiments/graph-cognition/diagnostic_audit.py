"""Audit archived independent reruns without Torch or model execution."""

import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read(path):
    if path.suffix == '.gz':
        with gzip.open(path, 'rt') as f:
            return json.load(f)
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def key(world):
    return json.dumps({k: v for k, v in world.items() if k not in ('uid', 'labels', 'redundant')}, sort_keys=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--archive', type=Path, required=True)
    args = parser.parse_args(); root = args.archive.resolve()
    folders = ('diagnostic', 'diagnostic-replay', 'dependency', 'dependency-replay')
    files = 0
    for folder in folders:
        base = root / folder
        manifest = read(base / 'manifest.json')['files']
        check(set(manifest) == {str(p.relative_to(base)) for p in base.rglob('*')
              if p.is_file() and p.name != 'manifest.json'}, 'Manifest coverage differs: ' + folder)
        for name, digest in manifest.items():
            check(sha(base / name) == digest, 'File hash changed: ' + folder + '/' + name)
            files += 1
    for name in ('data.json.gz', 'predictions.json.gz', 'summary.json', 'centroids.json', 'verification.json'):
        check(read(root / 'diagnostic' / name) == read(root / 'diagnostic-replay' / name), 'Diagnostic replay differs: ' + name)
    for name in ('environment.json', 'worlds.json', 'results.json'):
        check(read(root / 'dependency' / name) == read(root / 'dependency-replay' / name), 'Dependency replay differs: ' + name)
    parent = ROOT / 'artifacts/retention-v1'; parent_manifest = read(parent / 'manifest.json')['files']
    cfg = read(root / 'diagnostic/metadata.json')['config']
    check(sha(parent / 'manifest.json') == cfg['parent_manifest_sha256'], 'Parent identity changed')
    for name, digest in parent_manifest.items():
        check(sha(parent / name) == digest, 'Parent file changed: ' + name)
    for folder in folders:
        for checkpoint in (root / folder / 'checkpoints').glob('*.pt'):
            check(sha(checkpoint) == parent_manifest[checkpoint.name], 'Checkpoint changed')
    data = read(root / 'diagnostic/data.json.gz'); predictions = read(root / 'diagnostic/predictions.json.gz')
    summary = read(root / 'diagnostic/summary.json'); queries, outputs = 0, 0
    seen = set(); groups = {}
    for row in predictions:
        index = f"{row['seed']}/{row['group']}"
        check(index not in seen, 'Duplicate model/group'); seen.add(index)
        values = data[row['group']]; counts = Counter()
        for phase, pred in enumerate(row['predictions']):
            check(len(pred) == len(values), 'Prediction batch mismatch')
            for world, answer in zip(values, pred):
                check(len(answer) == world['n'], 'Node count mismatch')
                target = world['target']; truth = world['labels'][phase][target]
                counts['queries'] += 1; counts['target_errors'] += answer[target] != truth
                counts['truth_state_' + str(truth)] += 1
                counts['correct_state_' + str(truth)] += answer[target] == truth
                queries += 1; outputs += len(answer)
        counts['three_queries_all_correct'] = sum(all(row['predictions'][p][i][w['target']] == w['labels'][p][w['target']]
            for p in range(3)) for i, w in enumerate(values))
        for name, value in counts.items():
            check(summary[index].get(name, 0) == value, 'Summary differs from raw predictions')
        group = groups.setdefault(row['group'], {'accuracies': [], 'three_all': [], 'errors': 0, 'other_ancestors_correct': 0,
                                                 'truth_counts': {}, 'class_correct': {}})
        group['accuracies'].append(1 - counts['target_errors'] / counts['queries'])
        group['three_all'].append(counts['three_queries_all_correct'] / len(values))
        group['errors'] += counts['target_errors']
        group['other_ancestors_correct'] += summary[index].get('target_wrong_other_ancestor_readouts_correct', 0)
        for state in range(4):
            group['truth_counts'][str(state)] = group['truth_counts'].get(str(state), 0) + counts['truth_state_' + str(state)]
            group['class_correct'][str(state)] = group['class_correct'].get(str(state), 0) + counts['correct_state_' + str(state)]
    check(len(seen) == 120 and queries == 11520 and outputs == 552960, 'Run coverage mismatch')
    structural = 0
    for group, values in data.items():
        pattern = group.split('/')[1]
        for world in values:
            parents = {}
            for a, b, _ in world['edges']: parents.setdefault(b, []).append(a)
            def upstream(a, b):
                pending, visited = [b], set()
                while pending:
                    n = pending.pop()
                    if n == a: return True
                    if n not in visited:
                        visited.add(n); pending.extend(parents.get(n, []))
                return False
            new = {r: (a, b) for a, b, r in world['edges'] if r >= 2}
            check(len(new) == (1 if pattern.startswith('old_') else 2), 'New relation coverage')
            if pattern.startswith('old_'):
                source, _ = new[2 if pattern == 'old_A' else 3]
                check(world['ops'][source] != 0, 'Missing old upstream gate')
            else:
                a, b = new[2]; c, d = new[3]
                good = {'A_B': upstream(b, c), 'B_A': upstream(d, a),
                        'parallel': not upstream(b, c) and not upstream(d, a) and b != d,
                        'same_gate': b == d}[pattern]
                check(good, 'Incorrect probe structure')
            structural += 1
    unique = {key(w) for k, values in data.items() if k.startswith('3/') for w in values}
    check(len(unique) == 384, 'Duplicate input worlds')
    for group, values in data.items():
        if group.startswith('3/'):
            check([key(w) for w in values] == [key(w) for w in data['4/' + group[2:]]], 'Paired inputs differ')
    old = set()
    for path in (parent / 'data.json.gz', parent / 'development/data.json.gz'):
        for values in read(path).values(): old.update(key(w) for w in values)
    check(not unique & old, 'Exact input duplicate from E3b')
    result = {'hashed_files_in_four_runs': files, 'parent_hashed_files_unchanged': len(parent_manifest),
        'full_diagnostic_replay_equal': True, 'dependency_snapshot_replay_equal': True,
        'queries': queries, 'node_predictions': outputs, 'independent_input_worlds': len(unique),
        'structural_records_checked': structural, 'paired_stage_inputs_equal': True,
        'exact_input_overlap_with_e3b': 0, 'overlap_scope': 'Exact serialization excluding uid/labels/label-derived redundant flag; not graph-isomorphism independence proof',
        'groups': groups}
    (root / 'audit.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: v for k, v in result.items() if k != 'groups'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
