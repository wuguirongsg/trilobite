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
}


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
    visited: set[str] = set()

    def walk(cid: str, parent: str | None, parent_wrap: bool, grouping: int, trail: str) -> int:
        nonlocal colored_hits, entries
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

    return issues
