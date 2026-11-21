"""Expand existing frozen E3a gate failures without changing their definitions."""

import argparse
import json
from pathlib import Path

from continual_evaluate import gates
from evidence_run import write


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute():
        parser.error('Absolute path required')
    config = json.loads((args.run / 'metadata.json').read_text())['config']
    summary = json.loads((args.run / 'summary.json').read_text())
    assert gates(summary, config) == json.loads((args.run / 'gates.json').read_text())
    limits = config['learning_gates']; result = {}
    for mode, detail in summary['models'].items():
        cp = detail['checkpoints']; failures = []; retention = []
        cases = [('acquired', stage, part + '/' + task, False)
                 for stage, task in enumerate(('A', 'B', 'C', 'A2'), 1) for part in ('test', 'long')]
        cases += [('final_valid', 4, part + '/' + task, False)
                  for part in ('test', 'long') for task in ('A2', 'B', 'C')]
        cases += [('cooccurrence', stage, prefix + '/' + pair, True)
                  for stage, prefix in ((3, 'cross'), (4, 'corrected_cross')) for pair in ('AB', 'BC', 'CA')]
        for kind, stage, group, cross in cases:
            value = cp[str(stage)]['new'][group]
            sensitive = 'joint_sensitive_accuracy' if cross else 'sensitive_accuracy'
            thresholds = {'target_f1': limits['target_f1'], 'six_correct': limits['six_correct'],
                          sensitive: limits['cross_sensitive' if cross else 'sensitive']}
            for metric, threshold in thresholds.items():
                stats = value[metric]
                if stats['mean'] < threshold or stats['min'] < limits['seed_floor']:
                    failures.append({'kind': kind, 'stage': stage, 'group': group, 'metric': metric,
                                     'observed': stats, 'mean_minimum': threshold,
                                     'seed_minimum': limits['seed_floor']})
        for task, start, end in [('A', 1, 2), ('A', 1, 3), ('B', 2, 3), ('B', 2, 4), ('C', 3, 4)]:
            for part in ('test', 'long'):
                group = part + '/' + task
                a = cp[str(start)]['new'][group]['six_correct']['per_seed']
                b = cp[str(end)]['new'][group]['six_correct']['per_seed']
                for seed, before, after in zip(config['seeds'], a, b):
                    retention.append({'group': group, 'from_stage': start, 'to_stage': end,
                                      'seed': seed, 'before': before, 'after': after, 'drop': before - after,
                                      'passes': before - after <= limits['forgetting_max'] + 1e-12})
        result[mode] = {'threshold_misses': failures, 'retention_comparisons': retention,
                        'largest_valid_old_drop': max(v['drop'] for v in retention)}
    write(args.run / 'failure_analysis.json', {'posthoc': True, 'models': result})


if __name__ == '__main__':
    main()
