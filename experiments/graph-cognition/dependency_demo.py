"""Read-only real package-metadata demo; neural aggregation is not rule learning."""

import argparse
from datetime import datetime, timezone
import importlib.metadata as metadata
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys

from packaging.markers import default_environment
from packaging.requirements import Requirement, InvalidRequirement
from packaging.specifiers import SpecifierSet
import torch

from diagnostic_run import ROOT, BASE, SOURCES, digest, write, validate_sources, model_from
from evidence_worlds import EvidenceWorld, collate, oracle

STATE = ['未知', '满足', '不满足', '证据冲突']


def collect(roots):
    packages = []
    for root in roots:
        try:
            dist = metadata.distribution(root)
        except metadata.PackageNotFoundError:
            packages.append({'name': root, 'version': None, 'requires_python': None,
                             'requirements': [], 'installed_versions': {}})
            continue
        requires = list(dist.requires or []); versions = {}
        for raw in requires:
            try:
                name = Requirement(raw).name
                try:
                    versions[name] = metadata.version(name)
                except metadata.PackageNotFoundError:
                    versions[name] = None
            except InvalidRequirement:
                continue
        packages.append({'name': root, 'version': dist.version,
            'requires_python': dist.metadata.get('Requires-Python'), 'requirements': requires,
            'installed_versions': versions})
    receipt = subprocess.run([sys.executable, '-m', 'pip', '--disable-pip-version-check',
                              '--no-cache-dir', 'check'], capture_output=True, text=True, timeout=60)
    return {'captured_at_utc': datetime.now(timezone.utc).isoformat(), 'python': platform.python_version(),
            'interpreter': sys.executable, 'marker_environment': default_environment(), 'packages': packages,
            'pip_check': {'command': [sys.executable, '-m', 'pip', '--disable-pip-version-check', '--no-cache-dir', 'check'],
                          'exit_code': receipt.returncode, 'stdout': receipt.stdout, 'stderr': receipt.stderr}}


def evaluate_package(package, snapshot):
    facts = [{'statement': package['name'] + ' 已安装', 'state': 1 if package['version'] is not None else 2,
              'installed_version': package['version'], 'source': 'importlib.metadata'}]
    spec = package['requires_python']
    facts.append({'statement': 'Python ' + (spec or '未声明限制'),
                  'state': 1 if not spec or SpecifierSet(spec).contains(snapshot['python'], prereleases=True) else 2,
                  'installed_version': snapshot['python'], 'source': 'Requires-Python metadata'})
    for raw in package['requirements']:
        try:
            req = Requirement(raw)
            if req.marker and not req.marker.evaluate({**snapshot['marker_environment'], 'extra': ''}):
                continue
            actual = package['installed_versions'].get(req.name)
            if req.url or req.extras:
                value, reason = 0, 'URL/extras需额外解析，本实例不认证'
            elif actual is None:
                value, reason = 2, '未安装'
            else:
                value = 1 if req.specifier.contains(actual, prereleases=True) else 2
                reason = '已安装版本与声明约束比较'
            facts.append({'statement': raw, 'state': value, 'installed_version': actual,
                          'source': 'Requires-Dist metadata', 'reason': reason})
        except InvalidRequirement:
            facts.append({'statement': raw, 'state': 0, 'source': 'unparsed metadata'})
    return facts


def exact_status(states):
    return int(all(v in (1, 3) for v in states)) + 2 * int(any(v in (2, 3) for v in states))


def compile_world(name, facts):
    if len(facts) > 24 or len(facts) < 2:
        raise ValueError('This 48-node adapter supports 2..24 facts; refuses truncation')
    ops, edges = [0] * 48, []
    current = list(range(len(facts))); next_node = len(facts); depth = 0
    while len(current) > 1:
        layer = []
        for i in range(0, len(current), 2):
            pair = current[i:i + 2]
            if len(pair) == 1:
                layer.append(pair[0]); continue
            ops[next_node] = 1
            edges.extend([p, next_node, 0] for p in pair)
            layer.append(next_node); next_node += 1
        current = layer; depth += 1
    source = next((i for i, f in enumerate(facts) if f['state'] == 2), min(2, len(facts) - 1))
    events = [[i, f['state']] for i, f in enumerate(facts)] + [[-1, 0]] * (depth + 3)
    times = [len(events)]
    events += [[source, 0]] + [[-1, 0]] * (depth + 3); times.append(len(events))
    events += [[source, facts[source]['state']]] + [[-1, 0]] * (depth + 3); times.append(len(events))
    world = EvidenceWorld(name, 48, ops, edges, list(range(len(facts))), events, source,
                          current[0], times, [], False)
    world.labels = [oracle(world, t) for t in times]
    states = [f['state'] for f in facts]; withdrawn = list(states); withdrawn[source] = 0
    expected = [exact_status(states), exact_status(withdrawn), exact_status(states)]
    if [v[world.target] for v in world.labels] != expected:
        raise ValueError('Direct rule and graph oracle disagree')
    return world, expected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--snapshot', type=Path)
    parser.add_argument('--roots', nargs='+', default=['torch', 'matplotlib', 'streamlit'])
    args = parser.parse_args()
    if not args.output.is_absolute() or (args.snapshot and not args.snapshot.is_absolute()):
        parser.error('Use absolute paths; output must be unused')
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    config = json.loads((ROOT / 'protocol-diagnostic.json').read_text())
    if digest(BASE / 'manifest.json') != config['parent_manifest_sha256']:
        raise ValueError('Parent archive identity mismatch')
    meta = {'git_head': subprocess.check_output(['rtk', 'proxy', 'git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
            'source_sha256': {n: digest(ROOT / n) for n in SOURCES}, 'mode': 'replay' if args.snapshot else 'live',
            'scope': 'direct base dependency metadata only; no ABI or runtime compatibility certification'}
    validate_sources(meta); write(args.output / 'metadata.json', meta)
    snapshot = json.loads(args.snapshot.read_text()) if args.snapshot else collect(args.roots)
    write(args.output / 'environment.json', snapshot)
    cases, worlds = [], []
    for package in snapshot['packages']:
        facts = evaluate_package(package, snapshot)
        world, truth = compile_world(package['name'], facts); worlds.append(world)
        cases.append({'package': package['name'], 'version': package['version'], 'facts': facts,
            'withheld_fact': world.memory, 'exact_status': truth, 'neural_predictions': {}})
    checkpoint_dir = args.output / 'checkpoints'; checkpoint_dir.mkdir()
    parent = json.loads((BASE / 'manifest.json').read_text())
    for seed in config['seeds']:
        name = f'relation_all-{seed}-stage4.pt'; path = BASE / name
        if digest(path) != parent['files'][name]:
            raise ValueError('Model checkpoint mismatch')
        shutil.copyfile(path, checkpoint_dir / name); model = model_from(path, seed)
        before = {k: v.clone() for k, v in model.state_dict().items()}
        for phase in range(3):
            inputs, _, _, _ = collate(worlds, phase)
            with torch.no_grad():
                pred = model(inputs).argmax(-1)
            for row, world in enumerate(worlds):
                cases[row]['neural_predictions'].setdefault(str(seed), []).append(int(pred[row, world.target]))
        if any(not torch.equal(v, before[k]) for k, v in model.state_dict().items()):
            raise ValueError('Inference updated the model')
    live_right = sum(p[0] == c['exact_status'][0] for c in cases for p in c['neural_predictions'].values())
    branch_right = sum(p[i] == c['exact_status'][i] for c in cases
                       for p in c['neural_predictions'].values() for i in (1, 2))
    result = {'cases': cases, 'live_independent_package_cases': len(cases),
        'live_model_agreement': [live_right, len(cases) * len(config['seeds'])],
        'hypothetical_branch_agreement': [branch_right, len(cases) * len(config['seeds']) * 2],
        'learning_demonstrated': False, 'neural_incremental_value_demonstrated': False}
    write(args.output / 'results.json', result)
    write(args.output / 'worlds.json', [w.to_dict() for w in worlds])
    lines = ['# 本地软件依赖检查：真实输入演示（experimental）', '',
        '读取实际包元数据并运行pip check；检测的是`' + snapshot['interpreter'] + '`，不是正在运行的Trilobite侧车环境。',
        '范围仅为所选包的直接基础依赖/当前Python约束；不是完整传递依赖、extras、ABI或运行功能认证。', '',
        '| 软件包 | 版本 | 规则基线 | 神经模型五种子：观察→撤销证据假设→补回 |', '|---|---|---|---|']
    for c in cases:
        values = '; '.join(k + ':' + '→'.join(STATE[v] for v in p) for k, p in c['neural_predictions'].items())
        lines.append('| ' + c['package'] + ' | ' + str(c['version']) + ' | ' + STATE[c['exact_status'][0]] + ' | ' + values + ' |')
    lines += ['', '## 独立命令回执', '', '```text', snapshot['pip_check']['stdout'].strip(),
              snapshot['pip_check']['stderr'].strip(), '```', '', '## 判定依据']
    for c in cases:
        lines += ['', '### ' + c['package']]
        for f in c['facts']:
            lines.append('- ' + f['statement'] + '；检测版本=' + str(f.get('installed_version')) + '；' + STATE[f['state']])
    lines += ['', '## 证据边界', '',
        f'实际观察只有{len(cases)}个软件包；五种子是同一输入的模型重复，不是额外真实任务。神经模型与规则基线的观察一致次数为{live_right}/{len(cases)*5}。',
        '撤销/补回仅在内存中的假设分支重放，不是卸载或安装软件；假设分支不计真实观测样本。',
        'Streamlit案例在看到pip check冲突后选入，是诊断演示而非盲测；准确率不能外推。',
        '版本判断由显式规则适配器完成，图模型只计算组合状态。模型未做参数更新，没有证明领域规律学习、LLM优势或神经网络必要性；原R/E/S/V与E3b失败状态保留。', '',
        '重放：用同一实验Python执行`dependency_demo.py --snapshot /ABS/environment.json --output /ABS/NEW_OUTPUT`。']
    (args.output / 'demo.md').write_text('\n'.join(lines) + '\n')
    (args.output / 'sources').mkdir()
    for name in SOURCES:
        shutil.copyfile(ROOT / name, args.output / 'sources' / name)
    write(args.output / 'manifest.json', {'files': {str(p.relative_to(args.output)): digest(p)
        for p in args.output.rglob('*') if p.is_file()}})
    print(json.dumps({k: v for k, v in result.items() if k != 'cases'}), flush=True)


if __name__ == '__main__':
    main()
