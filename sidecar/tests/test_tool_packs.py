# sidecar/tests/test_tool_packs.py
from tlb_agent.tools.tool_packs import (
    PACK_CATALOG,
    build_pack_catalog,
    is_logic_reasoning_candidate,
    match_pack_ids,
    pack_prompt_sections,
    tools_for_packs,
)


def test_catalog_lists_five_packs():
    md = build_pack_catalog(loaded_ids=set())
    for pid in ("academic", "media", "database", "logic"):
        assert pid in md
    assert "load_tool_pack" in md


def test_tools_for_academic_includes_specialty_sources():
    """REQ-297：arXiv / GitHub / 维基百科检索随 academic 包按需挂载。"""
    names = {t.name for t in tools_for_packs(["academic"], tier="full")}
    for required in ("search_academic", "search_arxiv", "search_github", "search_wikipedia"):
        assert required in names


def test_specialty_sources_preload_academic_pack():
    """点名这三类来源时必须命中 academic，否则工具面里看不到对应工具。"""
    for text in ("arXiv 上最近的 GraphRAG 论文", "维基百科怎么说", "GitHub 上有没有现成的库"):
        assert "academic" in match_pack_ids(text)

def test_tools_for_database():
    names = {t.name for t in tools_for_packs(["database"], tier="full")}
    assert "query_database" in names
    assert "insert_rows" in names


def test_database_prompt_has_auth_rules():
    text = "\n".join(pack_prompt_sections(["database"]))
    assert "授权" in text


def test_match_optional_helper():
    assert "academic" in match_pack_ids("用 OpenAlex 搜论文")
    assert match_pack_ids("今天天气怎么样") == []


def test_match_logic_pack():
    assert "logic" in match_pack_ids("帮我用z3解一下斑马谜题")
    assert "logic" in match_pack_ids("这个排班约束满足问题怎么求解")


def test_match_implicit_logic_problem_without_z3_keywords():
    assert is_logic_reasoning_candidate(
        "三个人分别只能参加一个会议，甲不能和乙同场，怎么安排？"
    )
    assert "logic" in match_pack_ids(
        "如果 A 推出 B，B 推出 C，A 成立，C 是否必然成立？"
    )
    assert "logic" in match_pack_ids(
        "每个任务必须分配一个人，任何人不能同时做两个任务，如何分配？"
    )


def test_open_ended_analysis_does_not_match_logic():
    for text in (
        "帮我分析这套方案有没有矛盾",
        "比较两个产品方案的优缺点",
        "为什么这个架构的维护成本比较高？",
        "How can A and B compare these product strategies?",
        "Is it feasible to compare different product strategies?",
    ):
        assert not is_logic_reasoning_candidate(text)
        assert "logic" not in match_pack_ids(text)


def test_pack_catalog_constant():
    # 固定六类必须存在；新增的按需包（browser / capture 等）不应让该测试失效。
    assert {"academic", "media", "database", "logic", "operations_research", "game_theory"} <= set(PACK_CATALOG)


def test_tools_for_logic():
    names = {t.name for t in tools_for_packs(["logic"], tier="full")}
    assert "solve_with_z3" in names
    assert "start_z3_job" in names


def test_tools_for_operations_research():
    names = {t.name for t in tools_for_packs(["operations_research"], tier="full")}
    assert "solve_with_ortools" in names
    assert "start_ortools_job" in names


def test_tools_for_game_theory():
    names = {t.name for t in tools_for_packs(["game_theory"], tier="full")}
    assert "solve_with_openspiel" in names
    assert "start_openspiel_job" in names


def test_always_on_excludes_pack_tools():
    from tlb_agent.tools.registry import ALWAYS_ON_EXTRA
    names = {t.name for t in ALWAYS_ON_EXTRA}
    for banned in (
        "search_datacite", "generate_image", "list_databases",
        "note_graph_status", "generate_video_script", "query_database",
        "solve_with_z3", "start_z3_job",
        # REQ-297：专项检索改随 academic 包按需挂载，不得回流常驻。
        "search_arxiv", "search_github", "search_wikipedia",
    ):
        assert banned not in names
    # 异步 job 管理（含 python 长任务）属于 always-on
    for required in ("start_python_job", "check_job", "kill_job"):
        assert required in names


def test_start_python_job_is_high_privilege():
    from tlb_agent.tools.registry import HIGH_PRIVILEGE
    assert "start_python_job" in HIGH_PRIVILEGE
    assert "python_repl" in HIGH_PRIVILEGE
