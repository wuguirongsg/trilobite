"""内置技能「Agent 生成界面（A2UI）」的内容契约。

R4（REQ-69）：宿主靠技能里的构图指引教模型怎么组稿。指引本身若是错的——引用了目录里
没有的组件、或示例 JSON 与目录脱节——模型会照错写、再被 validator 拒掉，白烧一轮。

所以把指引也钉进契约：新增构图必须出现在技能里，且技能里所有 `json` 片段只能引用
A2UI 目录内的组件名（与 `sidecar/tlb_agent/a2ui/catalog.py` 保持同源）。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tlb_agent.a2ui.catalog import COMPONENTS
from tlb_agent.skills_loader import list_all_skills

REPO = Path(__file__).resolve().parents[2]
SKILL = REPO / "sidecar" / "skills" / "agent-generated-ui" / "SKILL.md"

# 技能里的构图清单：R4 新增「任务总览与决策」后应为五种。
EXPECTED_COMPOSITIONS = ["资讯速览", "方案对比", "选择表单", "实体清单", "任务总览与决策"]


def _skill_text() -> str:
    return SKILL.read_text(encoding="utf-8")


def test_skill_is_builtin_and_enabled(tmp_path):
    skills = {skill["id"]: skill for skill in list_all_skills(str(tmp_path))}
    assert skills["agent-generated-ui"]["source"] == "builtin"
    assert skills["agent-generated-ui"]["enabled"] is True


def test_skill_lists_all_compositions():
    text = _skill_text()
    missing = [name for name in EXPECTED_COMPOSITIONS if name not in text]
    assert missing == [], f"技能缺少构图：{missing}"


@pytest.mark.parametrize(
    "block", re.findall(r"```json\s*\n(.*?)```", SKILL.read_text(encoding="utf-8"), re.S)
)
def test_json_snippets_only_use_catalog_components(block: str):
    names = re.findall(r'"component"\s*:\s*"([^"]+)"', block)
    assert names, "技能里的 json 片段没有 component 字段"
    unknown = sorted({name for name in names if name not in COMPONENTS})
    assert unknown == [], f"技能 JSON 片段引用了目录外的组件：{unknown}"



# ── 示例必须自己先过门禁（validator + design-lint）────────────────────────────
# 只查「组件名在目录里」是不够的：示例引用不存在的 id、或一屏就踩中设计门禁，
# 模型照抄一样会白烧一轮重试。技能示例分两类：数组形式是可整段照抄的完整清单，
# 对象形式是单条片段（id 由模型自己补齐），后者不参与整树校验。


def _full_snippet_components() -> list[list]:
    import json

    blocks = re.findall(r"```json\s*\n(.*?)```", _skill_text(), re.S)
    components: list[list] = []
    for block in blocks:
        data = json.loads(block)
        if isinstance(data, list):
            components.append(data)
    return components


def test_skill_keeps_full_checklist_snippets():
    """防止正则或文档结构漂移导致下面的用例变成「0 参数全通过」。"""
    assert len(_full_snippet_components()) >= 2


@pytest.mark.parametrize("components", _full_snippet_components())
def test_full_snippets_pass_validation_and_lint(components):
    from tlb_agent.a2ui.catalog import CATALOG_ID
    from tlb_agent.a2ui.lint import lint_surface
    from tlb_agent.a2ui.validator import _apply_create, _apply_update_components, _check_tree

    errors: list = []
    surface = _apply_create(
        "skill_probe",
        {"surfaceId": "skill_probe", "catalogId": CATALOG_ID, "theme": {"themeId": "neutral"}},
        "/messages/0",
        errors,
    )
    assert surface is not None
    _apply_update_components(
        surface,
        {"surfaceId": "skill_probe", "components": components},
        "/messages/1",
        errors,
    )
    assert errors == [], "技能示例过不了 catalog 校验"
    assert _check_tree(surface) == [], "技能示例的组件树不自洽（id 引用断了）"
    # warn 也要为空：示例即最佳实践，不能自己踩设计门禁。
    assert lint_surface(list(surface["components"].values())) == [], "技能示例踩中了设计门禁"
