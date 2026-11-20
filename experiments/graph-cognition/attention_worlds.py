"""New J7 worlds using frozen J6 semantics and sampling, mixed training only."""

from arity_worlds import split
from paired_worlds import paired, TRANSFORMS


def data(config, confirm):
    result = {
        'train_mixed': split(config['train_seed'], config['train_count'], [2, 3], [2, 4],
                             [2, 3], False, 'train_mixed'),
        'dev_mixed': split(config['dev_seed'], config['dev_count'], [2, 3], [2, 4],
                           [2, 3], False, 'dev_mixed'),
    }
    if not confirm:
        return result
    specs = [('iid2', [2, 3], [2, 4], [2], False),
             ('seen3', [2, 3], [2, 4], [3], False),
             ('novel', [2, 3], [2, 4], [2, 3], True),
             ('deep', [4, 5], [2, 4], [2, 3], False),
             ('arity4', [2, 3], [2, 4], [4], False),
             ('arity5', [2, 3], [2, 4], [5], False),
             ('combined', [4, 5], [16, 32], [5], True)]
    for i, (name, depths, idles, fanins, novel) in enumerate(specs):
        result[name] = split(config['test_seed'] + i, config['test_count'], depths, idles,
                             fanins, novel, name)
    for i, (name, depths, novel) in enumerate([
            ('pair_iid', [2, 3], False), ('pair_novel', [2, 3], True), ('pair_deep', [4, 5], False)]):
        base = split(config['pair_seed'] + i, config['test_count'], depths, [2, 4], [2], novel, name)
        members = [paired(w, config['pair_seed'] + 100 + i * config['test_count'] + j)
                   for j, w in enumerate(base)]
        for kind in TRANSFORMS:
            result[name + '/' + kind] = [v[kind] for v in members]
    return result
