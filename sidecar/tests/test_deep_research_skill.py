from inknote_agent.skills_loader import list_all_skills, smart_load_skills


def test_deep_research_is_builtin_and_replaces_inknote_name(tmp_path):
    skills = {skill["id"]: skill for skill in list_all_skills(str(tmp_path))}

    assert "inknote-deep-research" not in skills
    assert skills["deep-research"]["source"] == "builtin"
    assert skills["deep-research"]["name"] == "深度研究"
    assert skills["deep-research"]["enabled"] is True


def test_deep_research_auto_loads_for_investigation_request(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["deep-research"],
        "帮我做一份竞品深度调研，要来源对比和证据归纳",
        str(tmp_path),
    )

    assert loaded == {"deep-research"}
    assert "证据链" in prompts[0]
    assert "create_plan" in prompts[0]
    assert "run_deep_analysis" in prompts[0]
    assert "InkNote" not in prompts[0]


def test_deep_research_does_not_load_for_product_help(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["deep-research"],
        "Trilobite 设置里 LLM 服务怎么配置？",
        str(tmp_path),
    )

    assert loaded == set()
    assert prompts == []
