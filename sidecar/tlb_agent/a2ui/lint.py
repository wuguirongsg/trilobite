"""A2UI 确定性设计门禁（design-lint）。

在 catalog 校验通过之后运行：只处理**能在组件树上判定**、且模型拿到反馈后
**可自动修**的问题。规则集、阈值与出处见
`docs/design/2026-10-07-a2ui-design-lint-rules.md`。

分级：

- ``error``：随 ``render_ui`` 的返回值回灌给模型，按既有「自纠一次」机制重试；
- ``warn`` ：不拦，附在返回的 ``warnings`` 里供模型参考。

本模块不做像素级判断（图片是否切题、屏占比、来源是否真实），那些留人工与固定样本。

阈值全部取自 `sidecar/skills/agent-generated-ui/SKILL.md` 已写给模型的编排规则，
避免出现「模型照技能写、门禁却拒」的自相矛盾。
"""

from __future__ import annotations

import re
from typing import Any, Iterator

__all__ = ["lint_surface", "RULES"]

# ── 阈值 ────────────────────────────────────────────────────────────────────
# L2 强调色预算：技能「一块界面最多 1~2 处彩色 tone」。
# 按**不同彩色角色**计数，而不是按出现次数——项目已验收的「任务总览」模板
# 用 error 标 P0、primary 标 P1（共 4 处、2 种角色），按次数算会把自家模板误报。
L2_ROLE_WARN, L2_ROLE_ERROR = 2, 4
L2_OCCURRENCE_WARN = 8
# L3 一屏条目数：技能「新闻首页最多 8 条」「实体一屏 3~6 条」。
L3_CONTAINER_ERROR = 8
L3_ENTITY_WARN = 6
L3_ENTRY_WARN = 12
# L4 长文：技能「不要把长文塞进一个 Text 或 Card 里逃避排版」。
L4_TEXT_WARN, L4_TEXT_ERROR = 800, 2000
L4_CARD_WARN = 1200
# L5 容器嵌套：Impeccable detect 在渲染页命中 nested-cards。
L5_GROUPING_ERROR = 3

# URL 类型属性：本来就该是地址，不参与「裸露 URL」扫描
_URL_PROPS = frozenset({"url", "href", "src", "image", "imageUrl"})
_URL_RE = re.compile(r"(?:https?://|www\.)", re.IGNORECASE)

_COLORED_TONES = frozenset({"primary", "secondary", "tertiary", "error"})
_COLORED_ACCENTS = frozenset({"primary", "secondary", "warning", "danger"})

_GROUPING = frozenset({"Card", "Section"})
_ENTRIES = frozenset({"NewsItem", "EntityItem", "Card"})

RULES: dict[str, str] = {
    "L1": "裸露 URL：正文里不要写地址，改放 Link.href / Image.src",
    "L2": "强调色预算：一块界面最多 1~2 种彩色 tone",
    "L3": "一屏条目数：单容器 ≤8；实体一屏 3~6 条",
    "L4": "长文：单个 Text ≤800 字，别把长文塞进一张 Card",
    "L5": "容器嵌套：Card / Section 不要连续套 3 层以上",
    "L6": "图片：同容器别放 2 张以上；条目里的图要给 size 或 ratio",
    "L7": "提交型交互：独立选择组必须能提交；Form 里的字段要有唯一 name 且不要自带 action",
    "L8": "视觉锚点：整张界面没有任何图标或图片，读起来会像一份文档",
}

# L7 表单字段数：技能「一屏 ≤8」的同构约束；一次提交上限是 20 键 / 2048 字节。
L7_FORM_FIELDS_WARN = 8
# L7 字段组件：Form 只收集这些组件的答案（其余组件照常渲染，不进 context）。
_FIELD_COMPONENTS = frozenset({"ChoiceGroup", "TextField"})


def _props_of(index: dict[str, Any], cid: str) -> dict[str, Any]:
    comp = index.get(cid)
    props = comp.get("props") if isinstance(comp, dict) else None
    return props if isinstance(props, dict) else {}


def _lint_submission_controls(index: dict[str, Any], issues: list[dict[str, Any]]) -> None:
    """L7：提交型交互必须「能提交」，并且一次交互只提交一次（REQ-104 / REQ-105）。

    为什么放在门禁而不是结构校验：`ChoiceGroup.action` 现在是可选属性（放进 Form 的字段
    不该自带提交入口），而「没有 action 的独立选择组就是一列点不动的选项」要看整棵树
    才判得出来——正是 design-lint 的职责。

    规则：
      - 独立 ChoiceGroup 没有 action → error（点不动）；
      - Form 里没有字段 → error（提交是空的）；
      - Form 里的字段缺 name / name 重复 → error（提交后分不清答案属于哪一问）；
      - Form 嵌 Form → error（提交归属不明确）；
      - Form 里的字段自带 action → warn（会被忽略，提交由 Form 负责）；
      - Form 字段数 > 8 → warn（一次提交上限 20 键 / 2KB）。

    刻意**不**做"同屏 ≥2 个独立选择组就提醒合并"：项目既有的 radix 基线样本里就有两个
    各自独立的选择组（"下一步先做哪个" / "验收时关注什么"），它们是两次独立决定，不是
    同一次决策的分屏——零误报基线（`test_a2ui_lint.py::test_baselines_have_no_issues_at_all`）
    会因此被打破。合并建议属于**编排偏好**，已经写在技能与工具描述里，不进门禁。
    """
    owner: dict[str, str] = {}
    member: dict[str, list[str]] = {}
    nested: list[str] = []
    standalone: list[tuple[str, str]] = []  # (组件 id, 引用链)
    visited: set[str] = set()

    def climb(cid: str, form: str | None, under_tabs: bool, trail: str) -> None:
        if cid in visited:
            return
        comp = index.get(cid)
        if not isinstance(comp, dict):
            return
        visited.add(cid)
        name = str(comp.get("component") or "")
        props = _props_of(index, cid)
        here = f"{trail}/{cid}" if trail else cid
        if name == "Form":
            if form is not None:
                nested.append(f"/components/{here}")
            form = cid
            member.setdefault(cid, [])
        elif form is not None and name in _FIELD_COMPONENTS:
            member.setdefault(form, []).append(cid)
            owner[cid] = form
        elif name == "ChoiceGroup" and not under_tabs:
            standalone.append((cid, f"/components/{here}"))
        for kid in _child_ids(props):
            climb(kid, form, under_tabs or name == "Tabs", here)

    if "root" in index:
        climb("root", None, False, "")

    for form_id, fields in member.items():
        if not fields:
            issues.append(_issue(
                "L7", "error", f"/components/{form_id}",
                "Form 里没有任何字段",
                "把要问的字段（ChoiceGroup / TextField）放进 children；空表单提交没有内容",
            ))
        seen: dict[str, str] = {}
        for field_id in fields:
            field_props = _props_of(index, field_id)
            component = str((index.get(field_id) or {}).get("component") or "")
            field_name = field_props.get("name")
            if not isinstance(field_name, str) or not field_name.strip():
                issues.append(_issue(
                    "L7", "error", f"/components/{field_id}/props/name",
                    f"Form 里的 {component} 没有 name",
                    '给字段写 name（如 name="order"）：提交时它是这条答案的字段名',
                ))
                continue
            if field_name in seen:
                issues.append(_issue(
                    "L7", "error", f"/components/{field_id}/props/name",
                    f"Form 里有两个字段都叫 {field_name}",
                    "改成互不相同的 name，否则提交后分不清哪条答案属于哪一问",
                ))
            seen.setdefault(field_name, field_id)
            if field_props.get("action"):
                issues.append(_issue(
                    "L7", "warn", f"/components/{field_id}/props/action",
                    f"Form 里的 {component} 还带着 action",
                    "去掉 action：提交由 Form 负责，字段自己的 action 会被忽略",
                ))
        if len(fields) > L7_FORM_FIELDS_WARN:
            issues.append(_issue(
                "L7", "warn", f"/components/{form_id}/props/children",
                f"这张表单有 {len(fields)} 个字段",
                "一次提交上限是 20 个字段 / 2KB，问题多了请拆成多屏或分几次提交",
            ))

    for path in nested:
        issues.append(_issue(
            "L7", "error", path,
            "Form 里又放了一个 Form",
            "把内层字段提到外层表单里，或拆成两次提交",
        ))

    for cid, path in standalone:
        if _props_of(index, cid).get("action"):
            continue
        issues.append(_issue(
            "L7", "error", f"{path}/props/action",
            "独立的选择组没有 action",
            "要么给它 action（name 必填），要么把它放进 Form，让表单一次提交",
        ))


def _issue(rule: str, severity: str, path: str, message: str, suggestion: str) -> dict[str, Any]:
    return {
        "code": "DESIGN_LINT",
        "rule": rule,
        "severity": severity,
        "message": message,
        "suggestion": suggestion,
        "path": path,
    }


def _strings(value: Any, skip: frozenset[str]) -> Iterator[str]:
    """递归取出属性里的字符串；``skip`` 里的键（URL 类型）整支跳过。"""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item, skip)
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key in skip:
                continue
            yield from _strings(item, skip)


def _child_ids(props: dict[str, Any]) -> list[str]:
    """取出 children 引用的组件 id（兼容 id 字符串与 {id}/{template} 对象）。"""
    ids: list[str] = []
    value = props.get("children")
    if not isinstance(value, list):
        return ids
    for item in value:
        if isinstance(item, str):
            ids.append(item)
        elif isinstance(item, dict):
            if isinstance(item.get("id"), str):
                ids.append(item["id"])
            elif isinstance(item.get("template"), dict):
                ref = item["template"].get("componentId")
                if isinstance(ref, str):
                    ids.append(ref)
    return ids


def lint_surface(components: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对一次 ``render_ui`` 产出的组件表跑确定性设计门禁。

    返回 issue 列表，每项含 ``rule`` / ``severity`` / ``message`` / ``suggestion`` / ``path``。
    ``path`` 是从 root 起的组件引用链，便于模型定位到具体组件。
    """
    index = {c.get("id"): c for c in components if isinstance(c, dict)}
    issues: list[dict[str, Any]] = []
    colored_roles: set[str] = set()
    colored_hits = 0
    entries = 0
    # L8 视觉锚点（REQ-110）：整张界面一处图标/图片都没有时，读起来就是一份文档。
    # 只数"真的会画出来的东西"——Icon/Image 节点、骨架组件上的 icon、条目自带的图。
    # 另记分组骨架数量：没有 Section/Card 的界面（纯列表、单卡片）本来就不需要图标，
    # 拿它报警只会变成噪声。
    visual_anchors = 0
    group_hosts = 0
    visited: set[str] = set()

    def walk(cid: str, parent: str | None, parent_wrap: bool, grouping: int, trail: str) -> int:
        nonlocal colored_hits, entries, visual_anchors, group_hosts
        comp = index.get(cid)
        if not isinstance(comp, dict):
            return 0
        if cid in visited:
            return 0
        visited.add(cid)

        name = str(comp.get("component") or "")
        raw_props = comp.get("props")
        props: dict[str, Any] = raw_props if isinstance(raw_props, dict) else {}
        here = f"{trail}/{cid}" if trail else cid
        subtree_text = 0

        # L1 裸露 URL
        flagged = False
        for key, value in props.items():
            if key in _URL_PROPS or flagged:
                continue
            for text in _strings(value, _URL_PROPS):
                if _URL_RE.search(text):
                    flagged = True
                    issues.append(_issue(
                        "L1", "error", f"/components/{here}/props/{key}",
                        "正文文本里出现了裸 URL",
                        "把地址放进 Link.href 或 Image.src，正文只留来源名",
                    ))
                    break

        # L2 强调色（汇总到外层判定）
        tone = props.get("tone")
        if isinstance(tone, str) and tone in _COLORED_TONES:
            colored_roles.add(tone)
            colored_hits += 1
        accent = props.get("accent")
        if isinstance(accent, str) and accent in _COLORED_ACCENTS:
            colored_roles.add(f"accent:{accent}")
            colored_hits += 1

        # L4 长文（Text）
        if name == "Text":
            body = props.get("text")
            if isinstance(body, str):
                size = len(body)
                if size > L4_TEXT_ERROR:
                    issues.append(_issue(
                        "L4", "error", f"/components/{here}/props/text",
                        f"单个 Text 有 {size} 字",
                        "拆成多条条目，结论移回正文",
                    ))
                elif size > L4_TEXT_WARN:
                    issues.append(_issue(
                        "L4", "warn", f"/components/{here}/props/text",
                        f"单个 Text 有 {size} 字，偏长",
                        "考虑拆成多条条目",
                    ))
                subtree_text += size

        # L5 容器嵌套
        depth = grouping + 1 if name in _GROUPING else grouping
        if name in _GROUPING and depth >= L5_GROUPING_ERROR:
            issues.append(_issue(
                "L5", "error", f"/components/{here}",
                f"Card / Section 连续嵌套 {depth} 层",
                "去掉内层容器，或把内层 Card 换成 List 的紧凑形制",
            ))

        # L6 图片档位
        if name == "Image":
            graded = bool(props.get("size") or props.get("ratio"))
            in_list = parent in {"List", "Card", "EntityItem"} or (parent == "Row" and parent_wrap)
            if in_list and not graded:
                issues.append(_issue(
                    "L6", "warn", f"/components/{here}",
                    "条目里的图片没给尺寸档位",
                    '缩略图给 size="s" 或 ratio="1:1"，否则一张图会占掉半屏',
                ))

        # L8 视觉锚点（汇总到外层判定）：只数真的会画出来的东西。
        if name in _GROUPING:
            group_hosts += 1
        picture = props.get("image") or props.get("imageUrl") or props.get("src")
        if (
            name in ("Icon", "Image")
            or (isinstance(props.get("icon"), str) and props["icon"])
            or (isinstance(picture, str) and picture)
        ):
            visual_anchors += 1

        if name in _ENTRIES:
            entries += 1

        kids = _child_ids(props)
        if kids:
            if len(kids) > L3_CONTAINER_ERROR:
                issues.append(_issue(
                    "L3", "error", f"/components/{here}/props/children",
                    f"单个容器直接放了 {len(kids)} 个子项",
                    "改成「头条 + 分类 + 其余条数」，或按分类拆 Tabs",
                ))
            images = sum(1 for k in kids if str((index.get(k) or {}).get("component")) == "Image")
            if images > 1:
                issues.append(_issue(
                    "L6", "warn", f"/components/{here}/props/children",
                    f"同一个容器里放了 {images} 张图",
                    "一条条目只留一张图",
                ))
            if (
                name == "Row"
                and props.get("wrap")
                and len(kids) > L3_ENTITY_WARN
                and all(str((index.get(k) or {}).get("component")) == "EntityItem" for k in kids)
            ):
                issues.append(_issue(
                    "L3", "warn", f"/components/{here}/props/children",
                    f"一屏放了 {len(kids)} 个 EntityItem",
                    "实体一屏 3~6 条，多了分 Section",
                ))

        wrap = bool(props.get("wrap"))
        for kid in kids:
            subtree_text += walk(kid, name, wrap, depth, here)

        if name == "Card" and subtree_text > L4_CARD_WARN:
            issues.append(_issue(
                "L4", "warn", f"/components/{here}",
                f"一张 Card 里塞了 {subtree_text} 字文本",
                "把内容拆成条目，别用一张卡承载长文",
            ))

        return subtree_text

    if "root" in index:
        walk("root", None, False, 0, "")

    _lint_submission_controls(index, issues)

    if len(colored_roles) > L2_ROLE_ERROR:
        issues.append(_issue(
            "L2", "error", "/components/root",
            f"用了 {len(colored_roles)} 种彩色语义角色",
            "最多 1~2 种彩色 tone，其余改 neutral",
        ))
    elif len(colored_roles) > L2_ROLE_WARN:
        issues.append(_issue(
            "L2", "warn", "/components/root",
            f"用了 {len(colored_roles)} 种彩色语义角色",
            "建议压到 1~2 种彩色 tone",
        ))
    if colored_hits > L2_OCCURRENCE_WARN:
        issues.append(_issue(
            "L2", "warn", "/components/root",
            f"彩色 tone 共出现 {colored_hits} 次",
            "全是彩色就等于没有彩色",
        ))

    if entries > L3_ENTRY_WARN:
        issues.append(_issue(
            "L3", "warn", "/components/root",
            f"条目型组件共 {entries} 条",
            "只保留重点条目，其余收进 DataTable 或按分类拆 Tabs",
        ))

    # L8 视觉锚点：一次确认、一条提示这种小卡片不该被要求配图标，纯列表/单卡片也不需要；
    # 只对"有分组骨架（Section/Card）却一处图标/图片都没有"的界面提醒——这正是界面
    # 退化成一份文档的形态（6 个组件以下通常本来就只有一两句话）。
    if visual_anchors == 0 and group_hosts > 0 and len(index) >= 6:
        issues.append(_issue(
            "L8", "warn", "/components/root",
            "整张界面没有任何图标或图片",
            "给 Section / Card / Stat 挂 icon（cloud / droplet / user / calendar…），"
            "或在合适的地方放一张真实图片：纯文字骨架读起来像文档",
        ))

    return issues
