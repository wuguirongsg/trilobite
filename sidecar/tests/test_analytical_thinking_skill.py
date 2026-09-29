from tlb_agent.skills_loader import list_all_skills, smart_load_skills


def test_analytical_thinking_is_builtin(tmp_path):
    skills = {skill["id"]: skill for skill in list_all_skills(str(tmp_path))}

    assert skills["analytical-thinking"]["source"] == "builtin"
    assert skills["analytical-thinking"]["name"] == "分析思维"
    assert skills["analytical-thinking"]["enabled"] is True


def test_analytical_thinking_auto_loads_for_root_cause(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["analytical-thinking"],
        "请做一次深度分析，解释为什么重试越多延迟越大",
        str(tmp_path),
    )

    assert loaded == {"analytical-thinking"}
    assert "submit_analysis_checkpoint" in prompts[0]
    assert "run_deep_analysis" in prompts[0]
    assert "create_plan" in prompts[0]


def test_analytical_thinking_does_not_load_for_file_edit(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["analytical-thinking"],
        "把 README 里的标题改成 Trilobite",
        str(tmp_path),
    )

    assert loaded == set()
    assert prompts == []
