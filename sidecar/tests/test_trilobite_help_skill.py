from inknote_agent.skills_loader import list_all_skills, smart_load_skills


def test_trilobite_help_is_builtin_and_enabled_by_default(tmp_path):
    skills = {skill["id"]: skill for skill in list_all_skills(str(tmp_path))}

    assert "inknote-help" not in skills
    assert "handwriting-notes" not in skills
    assert "knowledge-graph" not in skills
    assert "video" not in skills
    assert skills["trilobite-help"]["source"] == "builtin"
    assert skills["trilobite-help"]["enabled"] is True


def test_trilobite_help_auto_loads_for_chinese_product_question(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["trilobite-help"],
        "Trilobite 里 Agent 连不上，LLM 服务该怎么检查？",
        str(tmp_path),
    )

    assert loaded == {"trilobite-help"}
    assert len(prompts) == 1
    assert "保存并启用" in prompts[0]
    assert "工作区" in prompts[0]


def test_trilobite_help_auto_loads_for_english_troubleshooting_question(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["trilobite-help"],
        "How do I configure Git sync in Trilobite?",
        str(tmp_path),
    )

    assert loaded == {"trilobite-help"}
    assert prompts


def test_trilobite_help_contains_actionable_settings_reference(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["trilobite-help"],
        "Trilobite 设置里的 LLM 服务、搜索和 Git 同步都能配置什么？",
        str(tmp_path),
    )

    assert loaded == {"trilobite-help"}
    prompt = prompts[0]
    assert "保存配置" in prompt
    assert "保存并启用" in prompt
    assert "DuckDuckGo" in prompt
    assert "HTTPS Token" in prompt
    assert "插件" in prompt
    assert "没有" in prompt


def test_trilobite_help_explains_workspace_files(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["trilobite-help"],
        "Trilobite 工作区怎么打开和保存文件？",
        str(tmp_path),
    )

    assert loaded == {"trilobite-help"}
    prompt = prompts[0]
    assert "FILES" in prompt
    assert "文章采集" in prompt


def test_trilobite_help_does_not_load_for_unrelated_question(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["trilobite-help"],
        "请分析这道斑马逻辑谜题并证明唯一解",
        str(tmp_path),
    )

    assert loaded == set()
    assert prompts == []


def test_trilobite_help_does_not_load_for_generic_project_planning(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["trilobite-help"],
        "帮我规划一个为期六个月的研究项目",
        str(tmp_path),
    )

    assert loaded == set()
    assert prompts == []
