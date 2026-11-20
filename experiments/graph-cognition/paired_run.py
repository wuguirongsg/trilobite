"""Fixed-checkpoint J5 diagnosis, no fitting or test-time selection."""

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import platform
import subprocess
import tarfile

import numpy as np
import torch
from torch import nn

import evidence_worlds as worlds
from evidence_models import EvidenceCircuit
from evidence_run import predict, metric, write
import paired_worlds as pairs

ROOT = Path(__file__).resolve().parent
SOURCES = ('paired_worlds.py', 'paired_run.py', 'paired_review.py', 'test_paired.py',
           'protocol-paired.json', 'evidence_worlds.py', 'evidence_models.py', 'evidence_run.py', 'evidence_review.py')
MODES = ('original', 'scale', 'degree', 'scale_degree', 'deduplicate')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(inputs, mode):
    if mode != 'deduplicate':
        return inputs
    result = dict(inputs)
    seen, keep = set(), []
    for i, e in enumerate(zip(inputs['src'].tolist(), inputs['dst'].tolist(), inputs['rel'].tolist())):
        if e not in seen:
            seen.add(e)
            keep.append(i)
    for key in ('src', 'dst', 'rel'):
        result[key] = inputs[key][keep]
    degree = torch.zeros_like(inputs['degree']).flatten()
    degree.index_add_(0, result['dst'], torch.ones(len(keep)))
    result['degree'] = degree.unsqueeze(1) / 3
    return result


class Probe(nn.Module):
    def __init__(self, model, mode):
        super().__init__()
        if mode not in MODES:
            raise ValueError(mode)
        self.model, self.mode = model, mode

    def forward(self, inputs, intervention='none'):
        inputs = prepare(inputs, self.mode)
        # GRU input is [obs4, incoming16, op4, degree1]. We alter only
        # the two preregistered input channels, keeping every weight fixed.
        def hook(module, args):
            x, h = args
            incoming, degree = x[:, 4:20], x[:, 24:25]
            if self.mode in ('scale', 'scale_degree'):
                incoming = incoming * (2 / (3 * inputs['degree']).clamp_min(2))
            if self.mode in ('degree', 'scale_degree'):
                degree = degree.clamp_max(2 / 3)
            return torch.cat((x[:, :4], incoming, x[:, 20:24], degree), 1), h
        handle = self.model.cell.register_forward_pre_hook(hook)
        try:
            return self.model(inputs, intervention)
        finally:
            handle.remove()


def load_models(archive, seeds):
    result = {}
    with tarfile.open(archive, 'r:gz') as tar:
        for seed in seeds:
            # Read the exact member in memory; never extract archive paths.
            name = f'cache_forward-{seed}.pt'
            entries = [e for e in tar.getmembers() if Path(e.name).name == name]
            if len(entries) != 1 or not entries[0].isfile():
                raise ValueError('Missing or duplicate checkpoint')
            checkpoint = torch.load(io.BytesIO(tar.extractfile(entries[0]).read()), weights_only=True)
            if checkpoint['variant'] != 'cache_forward' or checkpoint['seed'] != seed:
                raise ValueError('Checkpoint identity mismatch')
            m = EvidenceCircuit(cached=True, tombstones=True)
            m.load_state_dict(checkpoint['state'])
            result[seed] = m
    return result


def measurements(base, changed, before, after):
    target_y, target_p, memory_y, memory_p = [], [], [], []
    flips, spoiled, six, both, triplets = [], [], [], [], []
    conflicts, unknown, phase_correct = [], [], [[], [], []]
    by_operator = {str(op): {'flips': [], 'correct': [], 'both': []} for op in (1, 2, 3)}
    examples = []
    for w, v, a, b in zip(base, changed, before, after):
        good_a, good_b, good_target = [], [], []
        for phase in range(3):
            y, p, old = v.labels[phase][v.target], b[phase][v.target], a[phase][w.target]
            my, mp = v.labels[phase][v.memory], b[phase][v.memory]
            target_y.append(y); target_p.append(p); memory_y.append(my); memory_p.append(mp)
            flip = old != p
            flips.append(flip)
            if old == y:
                spoiled.append(p != y)
            good_a += [old == y, a[phase][w.memory] == my]
            good_b += [p == y, mp == my]
            good_target.append(p == y)
            phase_correct[phase].append(p == y)
            op = by_operator[str(w.ops[w.target])]
            op['flips'].append(flip); op['correct'].append(p == y)
            if y == 3:
                conflicts.append(p == 3)
            if y == 0:
                unknown.append(p != 0)
            if old == y and p != y and len(examples) < 5:
                examples.append({'uid': w.uid, 'phase': phase, 'op': w.ops[w.target],
                                 'truth': y, 'before': old, 'after': p})
        six.append(all(good_b)); both.append(all(good_a + good_b)); triplets.append(all(good_target))
        by_operator[str(w.ops[w.target])]['both'].append(all(good_a + good_b))
    mean = lambda x: float(np.mean(x)) if len(x) else None
    return {'target_f1': metric(target_y, target_p, [0, 1, 2, 3])['f1'],
            'memory_f1': metric(memory_y, memory_p, [0, 1, 2])['f1'],
            'six_correct': mean(six), 'pair_six_correct': mean(both), 'target_triplet_correct': mean(triplets),
            'flip_rate': mean(flips), 'spoiled_given_base_correct': mean(spoiled),
            'conflict_recall': mean(conflicts), 'unknown_false_support': mean(unknown),
            'counts': {'worlds': len(base), 'queries': len(flips), 'base_correct': len(spoiled),
                       'unknown': len(unknown), 'conflict': len(conflicts)},
            'phase_accuracy': [mean(x) for x in phase_correct],
            'operator': {op: {k: {'rate': mean(x), 'count': len(x)} for k, x in fields.items()}
                         for op, fields in by_operator.items()}, 'spoiled_examples': examples}


def summarize(rows):
    result = {}
    keys = ('target_f1', 'memory_f1', 'six_correct', 'pair_six_correct', 'flip_rate',
            'spoiled_given_base_correct', 'unknown_false_support', 'conflict_recall')
    for mode in MODES:
        result[mode] = {}
        for group, cases in rows[0]['scores'][mode].items():
            result[mode][group] = {}
            for kind in cases:
                result[mode][group][kind] = {}
                for key in keys:
                    values = [r['scores'][mode][group][kind][key] for r in rows]
                    result[mode][group][kind][key] = None if values[0] is None else {
                        'mean': float(np.mean(values)), 'per_seed': values,
                        'min': min(values), 'max': max(values)}
    return result


def gates(summary, limits):
    result = {}
    for mode, groups in summary.items():
        cases = [case for g in groups.values() for case in g.values()]
        checks = {}
        for key in ('target_f1', 'memory_f1', 'pair_six_correct', 'conflict_recall'):
            checks[key] = all(c[key] is not None and c[key]['mean'] >= limits[key] for c in cases)
        for key in ('flip_rate', 'spoiled_given_base_correct', 'unknown_false_support'):
            checks[key] = all(c[key] is not None and c[key]['mean'] <= limits[key] for c in cases)
        checks['seed_floor'] = all(c['pair_six_correct']['min'] >= limits['seed_floor'] for c in cases)
        result[mode] = {**checks, 'passes': all(checks.values())}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.output.is_absolute():
        parser.error('Use absolute output')
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    config = json.loads((ROOT / 'protocol-paired.json').read_text())
    archive = ROOT / 'artifacts/evidence-v1/checkpoints.tar.gz'
    if digest(archive) != config['checkpoint_archive_sha256']:
        raise ValueError('Checkpoint archive changed')
    data = pairs.make_data(config)
    metadata = {'config': config, 'git_head': subprocess.check_output(
        ['rtk', 'proxy', 'git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'source_sha256': {n: digest(ROOT / n) for n in SOURCES},
        'data_sha256': {g: {k: worlds.fingerprint(v) for k, v in cases.items()} for g, cases in data.items()},
        'python': platform.python_version(), 'torch': torch.__version__, 'numpy': np.__version__}
    write(args.output / 'metadata.json', metadata)
    with gzip.open(args.output / 'data.json.gz', 'wt') as f:
        json.dump({g: {k: [w.to_dict() for w in v] for k, v in cases.items()} for g, cases in data.items()}, f)
    cached = {g: {k: worlds.cache(v, config['batch_size']) for k, v in cases.items()} for g, cases in data.items()}
    rows = []
    for seed, model in load_models(archive, config['seeds']).items():
        row = {'seed': seed, 'scores': {}, 'predictions': {}}
        for mode in MODES:
            probe = Probe(model, mode)
            row['scores'][mode], row['predictions'][mode] = {}, {}
            for group, cases in data.items():
                pred = {kind: predict(probe, cached[group][kind]) for kind in pairs.TRANSFORMS}
                row['predictions'][mode][group] = pred
                row['scores'][mode][group] = {kind: measurements(cases['base'], v, pred['base'], pred[kind])
                                                   for kind, v in cases.items()}
            print(json.dumps({'seed': seed, 'mode': mode, 'complete': True}), flush=True)
        rows.append(row)
        with gzip.open(args.output / 'results.json.gz', 'wt') as f:
            json.dump(rows, f)
    summary = summarize(rows)
    write(args.output / 'summary.json', summary)
    write(args.output / 'gates.json', gates(summary, config['gates']))


if __name__ == '__main__':
    main()
