"""Frozen E3a learning/retention/correction/composition criteria."""

import numpy as np

import attention_run as j7


def stats(values):
    if any(v is None for v in values):
        return None
    return {'mean': float(np.mean(values)), 'min': min(values), 'max': max(values), 'per_seed': values}


def correction(detail, data, part):
    old, new = data[part + '/A'], data[part + '/A2']
    before = detail['checkpoints']['3']['new'][part + '/A2']['predictions']
    after = detail['checkpoints']['4']['new'][part + '/A2']['predictions']
    a, b, changed_worlds = [], [], 0
    for w, v, p, q in zip(old, new, before, after):
        world_changed = False
        for phase in range(3):
            if w.labels[phase][w.target] != v.labels[phase][v.target]:
                truth = v.labels[phase][v.target]
                a.append(p[phase][w.target] == truth); b.append(q[phase][v.target] == truth)
                world_changed = True
        changed_worlds += world_changed
    return {'changed_queries': len(a), 'changed_worlds': changed_worlds,
            'before': float(np.mean(a)) if a else None,
            'after': float(np.mean(b)) if b else None,
            'gain': float(np.mean(b) - np.mean(a)) if a else None}


def summarize(rows, data, config):
    result = {'models': {}}
    keys = ('target_f1', 'memory_f1', 'six_correct', 'sensitive_accuracy', 'joint_sensitive_accuracy',
            'withdraw_changed_accuracy', 'restore_accuracy', 'conflict_recall', 'unknown_false_definite')
    for mode in config['modes']:
        model = {'checkpoints': {}, 'correction': {}}
        for stage, entry in rows[0]['models'][mode]['checkpoints'].items():
            model['checkpoints'][stage] = {'new': {}, 'old': {}}
            for section in ('new', 'old'):
                for group in entry[section]:
                    fields = {}
                    for key in keys:
                        if section == 'old' and key.startswith(('sensitive', 'joint_')):
                            continue
                        values = []
                        for row in rows:
                            item = row['models'][mode]['checkpoints'][stage][section][group]
                            values.append(item[key.split('_')[0]]['f1'] if key.endswith('_f1') else item[key])
                        fields[key] = stats(values)
                    model['checkpoints'][stage][section][group] = fields
        for part in ('test', 'long'):
            values = [correction(r['models'][mode], data, part) for r in rows]
            model['correction'][part] = {key: stats([v[key] for v in values])
                                         for key in ('before', 'after', 'gain')}
            model['correction'][part]['changed_queries'] = values[0]['changed_queries']
            model['correction'][part]['changed_worlds'] = values[0]['changed_worlds']
        result['models'][mode] = model
    old_rows = [{'seed': r['seed'], 'models': {m: r['models'][m]['final_old'] for m in config['modes']}}
                for r in rows]
    result['old_full'] = j7.summarize(old_rows, {**config, 'variants': config['modes']})
    return result


def gates(summary, config):
    limits = config['learning_gates']
    old = j7.gates(summary['old_full'], {**config, 'variants': config['modes']})
    result = {}
    for mode, detail in summary['models'].items():
        cp = detail['checkpoints']

        def good(value, cross=False):
            sensitive = value['joint_sensitive_accuracy' if cross else 'sensitive_accuracy']
            return (sensitive is not None and value['target_f1']['mean'] >= limits['target_f1'] and
                    value['six_correct']['mean'] >= limits['six_correct'] and
                    sensitive['mean'] >= limits['cross_sensitive' if cross else 'sensitive'] and
                    all(value[k]['min'] >= limits['seed_floor']
                        for k in ('target_f1', 'six_correct')) and sensitive['min'] >= limits['seed_floor'])

        acquired = all(good(cp[str(stage)]['new'][part + '/' + task])
                       for stage, task in enumerate(('A', 'B', 'C', 'A2'), 1) for part in ('test', 'long'))
        final = all(good(cp['4']['new'][part + '/' + task])
                    for part in ('test', 'long') for task in ('A2', 'B', 'C'))
        gains = []
        for stage, task in enumerate(('A', 'B', 'C'), 1):
            base_stage = '0'
            baseline = cp[base_stage]['new']['test/' + task]['sensitive_accuracy']['per_seed']
            learned = cp[str(stage)]['new']['test/' + task]['sensitive_accuracy']['per_seed']
            differences = [a - b for a, b in zip(learned, baseline)]
            gains.append(float(np.mean(differences)) >= limits['gain'] and
                         sum(v > 0 for v in differences) >= limits['positive_seeds'])
        retention = True
        for task, start, end in [('A', 1, 2), ('A', 1, 3), ('B', 2, 3), ('B', 2, 4), ('C', 3, 4)]:
            for part in ('test', 'long'):
                a = cp[str(start)]['new'][part + '/' + task]['six_correct']['per_seed']
                b = cp[str(end)]['new'][part + '/' + task]['six_correct']['per_seed']
                retention &= all(x - y <= limits['forgetting_max'] + 1e-12 for x, y in zip(a, b))
        corrected = all(detail['correction'][part]['changed_worlds'] >= limits['correction_worlds_min'] and
                        detail['correction'][part]['after'] is not None and
                        detail['correction'][part]['after']['mean'] >= limits['correction_accuracy'] and
                        detail['correction'][part]['after']['min'] >= limits['seed_floor'] and
                        detail['correction'][part]['gain']['mean'] >= limits['gain'] and
                        sum(v > 0 for v in detail['correction'][part]['gain']['per_seed']) >= limits['positive_seeds']
                        for part in ('test', 'long'))
        composition = all(good(cp[str(stage)]['new'][prefix + '/' + pair], True)
                          for stage, prefix in [(3, 'cross'), (4, 'corrected_cross')]
                          for pair in ('AB', 'BC', 'CA'))
        checks = {'acquired_iid_and_long': acquired, 'new_sensitive_gain': all(gains),
                  'final_valid_tasks': final, 'retention_per_seed': bool(retention),
                  'correction': corrected, 'unseen_rule_cooccurrence': composition,
                  'j7_regression': old[mode]['passes']}
        result[mode] = {**checks, 'passes': all(checks.values())}
    return result
