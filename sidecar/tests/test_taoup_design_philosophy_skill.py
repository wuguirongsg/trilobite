"""TAOUP 设计哲学与判据 — 内置技能回归测试。

验收要点（REQ-13）：
- source == "builtin"，默认 enabled=True（不依赖 enabled.json）
- 无 vault 同名遮蔽（vault 为空时该 id 仍唯一来自 builtin）
- 可加载 prompt，且含三层结构（哲学 P0-P6 / 判据 M1-M10 / 不迁移清单）
"""

from tlb_agent.skills_loader import list_all_skills, load_skill_prompt

SKILL_ID = "taoup-design-philosophy"


def test_taoup_skill_is_builtin_and_enabled_by_default(tmp_path):
    skills = {skill["id"]: skill for skill in list_all_skills(str(tmp_path))}

    assert SKILL_ID in skills
    assert skills[SKILL_ID]["source"] == "builtin"
    assert skills[SKILL_ID]["enabled"] is True


def test_taoup_skill_not_shadowed_by_vault(tmp_path):
    """vault 为空时，该 id 只能来自 builtin（唯一一份，无遮蔽）。"""
    matches = [s for s in list_all_skills(str(tmp_path)) if s["id"] == SKILL_ID]

    assert len(matches) == 1
    assert matches[0]["source"] == "builtin"


def test_taoup_skill_prompt_loadable_and_has_three_layers(tmp_path):
    prompt = load_skill_prompt(SKILL_ID, str(tmp_path))

    assert prompt is not None
    # 第一层：哲学总纲
    assert "P0" in prompt
    assert "P1" in prompt and "KISS" in prompt
    assert "Worse is Better" in prompt
    # 第二层：方法判据
    assert "M1" in prompt
    assert "M10" in prompt
    # 第三层：不迁移清单
    assert "不迁移" in prompt or "不照搬" in prompt
    # P5 边界例外必须存在（防止 Worse-is-Better 侵蚀正确性）
    assert "边界" in prompt
