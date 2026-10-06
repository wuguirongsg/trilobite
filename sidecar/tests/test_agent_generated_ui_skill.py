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
