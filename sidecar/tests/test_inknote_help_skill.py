from inknote_agent.skills_loader import list_all_skills, smart_load_skills


def test_inknote_help_is_builtin_and_enabled_by_default(tmp_path):
    skills = {skill["id"]: skill for skill in list_all_skills(str(tmp_path))}

    assert skills["inknote-help"]["source"] == "builtin"
    assert skills["inknote-help"]["enabled"] is True


def test_inknote_help_auto_loads_for_chinese_product_question(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["inknote-help"],
        "InkNote 里的计划执行完了，为什么笔记列表没有生成结果？",
        str(tmp_path),
    )

    assert loaded == {"inknote-help"}
    assert len(prompts) == 1
    assert "计划步骤先生成 Artifact" in prompts[0]


def test_inknote_help_auto_loads_for_english_troubleshooting_question(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["inknote-help"],
        "How do I configure Git sync in InkNote?",
        str(tmp_path),
    )

    assert loaded == {"inknote-help"}
    assert prompts


def test_inknote_help_contains_actionable_settings_reference(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["inknote-help"],
        "InkNote 设置里的 LLM 服务、搜索和 Git 同步都能配置什么？",
        str(tmp_path),
    )

    assert loaded == {"inknote-help"}
    prompt = prompts[0]
    assert "保存配置" in prompt
    assert "保存并启用" in prompt
    assert "DuckDuckGo" in prompt
    assert "HTTPS Token" in prompt


def test_inknote_help_auto_loads_for_article_capture_question(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["inknote-help"],
        "文章采集里的 AI 深度采集和快速采集有什么区别？",
        str(tmp_path),
    )

    assert loaded == {"inknote-help"}
    assert "两种采集模式" in prompts[0]
    assert "AI 归纳整理" in prompts[0]
    assert "快速录入" in prompts[0]


def test_inknote_help_explains_project_workflow(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["inknote-help"],
        "InkNote 项目模块里的材料、上下文、结构和任务怎么用？",
        str(tmp_path),
    )

    assert loaded == {"inknote-help"}
    prompt = prompts[0]
    assert "六个项目 Tab" in prompt
    assert "我从哪里得到信息" in prompt
    assert "需要保持一致的事实" in prompt
    assert "派给 Agent" in prompt


def test_inknote_help_does_not_load_for_unrelated_question(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["inknote-help"],
        "请分析这道斑马逻辑谜题并证明唯一解",
        str(tmp_path),
    )

    assert loaded == set()
    assert prompts == []


def test_inknote_help_does_not_load_for_generic_project_planning(tmp_path):
    prompts, _catalog, loaded = smart_load_skills(
        ["inknote-help"],
        "帮我规划一个为期六个月的研究项目",
        str(tmp_path),
    )

    assert loaded == set()
    assert prompts == []
