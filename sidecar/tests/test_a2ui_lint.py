"""A2UI design-lint 单测。

两部分：

1. 每条规则一个反例（被拦）+ 一个正例（放行）；
2. 零误报基线——用项目已有的 5 个固定样本（新闻 / 实体 / 任务总览 / 对比 / Radix 交互）
   断言**一条 issue 都不该有**。基线里出现命中，说明阈值定错了，不要反过来改样本。
"""

from __future__ import annotations

import json

from tlb_agent.a2ui.lint import lint_surface


# ── 小工具 ──────────────────────────────────────────────────────────────────

def _errors(components):
    return [i for i in lint_surface(components) if i["severity"] == "error"]


def _warns(components):
    return [i for i in lint_surface(components) if i["severity"] == "warn"]


def _rules(issues):
    return {i["rule"] for i in issues}


def _col(children, cid="root", **extra):
    props = {"children": children}
    props.update(extra)
    return {"id": cid, "component": "Column", "props": props}


def _text(cid, value, variant="body"):
    return {"id": cid, "component": "Text", "props": {"text": value, "variant": variant}}


def _stat(cid, tone=None):
    props = {"value": "1", "label": "示例"}
    if tone:
        props["tone"] = tone
    return {"id": cid, "component": "Stat", "props": props}


def _chip(cid, tone=None):
    props = {"label": "标签"}
    if tone:
        props["tone"] = tone
    return {"id": cid, "component": "Chip", "props": props}


# ── L1 裸露 URL ─────────────────────────────────────────────────────────────

def test_l1_bare_url_in_text_is_error():
    comps = [_col(["t"]), _text("t", "详见 https://example.com/x")]
    assert "L1" in _rules(_errors(comps))


def test_l1_url_props_are_allowed():
    comps = [
        _col(["l", "n"]),
        {"id": "l", "component": "Link", "props": {"label": "原文", "href": "https://example.com/x"}},
        {"id": "n", "component": "NewsItem", "props": {
            "headline": "标题", "summary": "摘要", "source": "示例通讯社",
            "url": "https://example.com/x", "imageUrl": "https://example.com/x.png"}},
    ]
    assert lint_surface(comps) == []


def test_l1_table_cell_url_is_error():
    comps = [
        _col(["d"]),
        {"id": "d", "component": "DataTable", "props": {
            "columns": ["来源"], "rows": [["见 www.example.com"]]}},
    ]
    assert "L1" in _rules(_errors(comps))


def test_l1_reports_at_most_once_per_component():
    comps = [_col(["t"]), _text("t", "a https://a.com b https://b.com")]
    assert len([i for i in _errors(comps) if i["rule"] == "L1"]) == 1


# ── L2 强调色预算 ───────────────────────────────────────────────────────────

def test_l2_five_colored_roles_is_error():
    comps = [
        _col(["s1", "s2", "s3", "s4", "sec"]),
        _stat("s1", "primary"), _stat("s2", "secondary"),
        _stat("s3", "tertiary"), _stat("s4", "error"),
        {"id": "sec", "component": "Section", "props": {
            "title": "x", "children": ["t"], "accent": "primary"}},
        _text("t", "hi"),
    ]
    assert "L2" in _rules(_errors(comps))


def test_l2_three_colored_roles_is_warn_only():
    comps = [
        _col(["a", "b", "c"]),
        _stat("a", "primary"), _stat("b", "secondary"), _stat("c", "tertiary"),
    ]
    assert "L2" in _rules(_warns(comps))
    assert _errors(comps) == []


def test_l2_project_template_shape_is_clean():
    """项目已验收的「任务总览」形态：error 标 P0、primary 标 P1（4 处、2 种角色）。"""
    comps = [
        _col(["s1", "s2", "pr"]),
        _stat("s1", "error"), _stat("s2", "primary"),
        {"id": "pr", "component": "Row", "props": {"children": ["p1", "p2"], "wrap": True}},
        _chip("p1", "error"), _chip("p2", "error"),
    ]
    assert lint_surface(comps) == []


# ── L3 一屏条目数 ───────────────────────────────────────────────────────────

def _list_of(count):
    kids = [f"c{i}" for i in range(count)]
    comps = [_col(["l"]), {"id": "l", "component": "List", "props": {"children": kids}}]
    comps += [_chip(k) for k in kids]
    return comps


def test_l3_container_over_eight_is_error():
    assert "L3" in _rules(_errors(_list_of(9)))


def test_l3_eight_is_allowed():
    assert lint_surface(_list_of(8)) == []


def test_l3_entity_row_over_six_is_warn():
    ids = [f"e{i}" for i in range(7)]
    comps = [_col(["row"]), {"id": "row", "component": "Row", "props": {"children": ids, "wrap": True}}]
    comps += [{"id": i, "component": "EntityItem", "props": {"title": f"实体 {i}"}} for i in ids]
    assert "L3" in _rules(_warns(comps))
    assert _errors(comps) == []


# ── L4 长文塞容器 ───────────────────────────────────────────────────────────

def test_l4_very_long_text_is_error():
    comps = [_col(["t"]), _text("t", "字" * 2001)]
    assert "L4" in _rules(_errors(comps))


def test_l4_medium_text_is_warn_only():
    comps = [_col(["t"]), _text("t", "字" * 900)]
    assert "L4" in _rules(_warns(comps))
    assert _errors(comps) == []


def test_l4_short_text_is_clean():
    assert lint_surface([_col(["t"]), _text("t", "一句话结论")]) == []


# ── L5 容器嵌套 ─────────────────────────────────────────────────────────────

def test_l5_three_nested_groups_is_error():
    comps = [
        _col(["a"]),
        {"id": "a", "component": "Section", "props": {"title": "A", "children": ["b"]}},
        {"id": "b", "component": "Card", "props": {"children": ["c"]}},
        {"id": "c", "component": "Section", "props": {"title": "C", "children": ["t"]}},
        _text("t", "x"),
    ]
    assert "L5" in _rules(_errors(comps))


def test_l5_two_levels_is_clean():
    comps = [
        _col(["a"]),
        {"id": "a", "component": "Section", "props": {"title": "A", "children": ["b"]}},
        {"id": "b", "component": "Card", "props": {"children": ["t"]}},
        _text("t", "x"),
    ]
    assert lint_surface(comps) == []


# ── L6 图片密度与档位 ───────────────────────────────────────────────────────

def test_l6_two_images_in_one_container_is_warn():
    comps = [
        _col(["row"]),
        {"id": "row", "component": "Row", "props": {"children": ["i1", "i2"], "wrap": True}},
        {"id": "i1", "component": "Image", "props": {"src": "https://example.com/a.png", "size": "s"}},
        {"id": "i2", "component": "Image", "props": {"src": "https://example.com/b.png", "size": "s"}},
    ]
    assert "L6" in _rules(_warns(comps))


def test_l6_thumbnail_without_grade_is_warn():
    comps = [
        _col(["l"]),
        {"id": "l", "component": "List", "props": {"children": ["i"]}},
        {"id": "i", "component": "Image", "props": {"src": "https://example.com/a.png"}},
    ]
    assert "L6" in _rules(_warns(comps))


def test_l6_thumbnail_with_grade_is_clean():
    comps = [
        _col(["l"]),
        {"id": "l", "component": "List", "props": {"children": ["i"]}},
        {"id": "i", "component": "Image", "props": {
            "src": "https://example.com/a.png", "ratio": "1:1", "size": "s"}},
    ]
    assert lint_surface(comps) == []


# ── 零误报基线：项目已有的 5 个固定样本（与 ui/dev/a2ui-baseline-fixtures.ts 一致）──

_NEWS_IMAGE = "https://picsum.photos/seed/a2ui-baseline-news/640/360"
_NEWS_IMAGE_SMALL = "https://picsum.photos/seed/a2ui-baseline-news-2/320/180"
_ENTITY_IMAGE = "https://picsum.photos/seed/a2ui-baseline-entity/320/320"

BASELINE_NEWS = [
    {"id": "root", "component": "Column", "props": {"children": ["lead", "world", "biz"]}},
    {"id": "lead", "component": "NewsItem", "props": {
        "headline": "白宫发布 AI 安全协议框架，多家厂商签署自愿承诺",
        "summary": "框架要求对高风险模型做上线前评估与事件上报；参与厂商称将在下一季度公布执行细节。",
        "source": "示例通讯社", "url": "https://example.com/news/ai-safety-framework",
        "imageUrl": _NEWS_IMAGE, "imageAlt": "AI 安全协议框架示意", "category": "科技",
        "time": "2026-10-05 18:00", "prominence": "lead"}},
    {"id": "world", "component": "Section", "props": {
        "title": "国际", "subtitle": "4 条", "variant": "editorial", "children": ["worldList"]}},
    {"id": "worldList", "component": "List", "props": {"children": ["w1", "w2", "w3", "w4"]}},
    {"id": "w1", "component": "NewsItem", "props": {
        "headline": "欧盟就数据中心能耗披露规则达成初步一致",
        "summary": "新规拟要求大型数据中心按季度披露用电与水资源消耗，2027 年起分阶段生效。",
        "source": "示例日报", "url": "https://example.com/news/eu-datacenter",
        "category": "国际", "time": "2026-10-05 15:20"}},
    {"id": "w2", "component": "NewsItem", "props": {
        "headline": "多国央行维持利率不变，关注通胀回落路径",
        "summary": "会议纪要显示决策者认为通胀仍高于目标，但下行趋势为后续调整留出空间。",
        "source": "示例财经", "url": "https://example.com/news/rates-hold",
        "imageUrl": _NEWS_IMAGE_SMALL, "imageAlt": "央行利率决议示意图",
        "category": "国际", "time": "2026-10-05 13:05"}},
    {"id": "w3", "component": "NewsItem", "props": {
        "headline": "跨境数据流动试点扩容，新增三个行业",
        "summary": "试点允许在合规前提下先行开放数据出境通道，覆盖金融、医疗与汽车。",
        "source": "示例观察", "url": "https://example.com/news/data-pilot",
        "category": "国际", "time": "2026-10-05 11:40"}},
    {"id": "w4", "component": "NewsItem", "props": {
        "headline": "极端天气影响港口运营，部分航线延误",
        "summary": "连续强降雨导致装卸效率下降，多家航运公司发布延误通知。",
        "source": "示例晚报", "url": "https://example.com/news/port-delay", "category": "国际"}},
    {"id": "biz", "component": "Section", "props": {
        "title": "商业", "subtitle": "3 条", "variant": "editorial", "children": ["bizList"]}},
    {"id": "bizList", "component": "List", "props": {"children": ["b1", "b2", "b3"]}},
    {"id": "b1", "component": "NewsItem", "props": {
        "headline": "芯片代工厂上调资本开支，聚焦先进制程",
        "summary": "公司表示需求能见度提升至明年下半年，将优先扩充关键制程产能。",
        "source": "示例科技", "url": "https://example.com/news/fab-capex",
        "category": "商业", "time": "2026-10-05 10:15"}},
    {"id": "b2", "component": "NewsItem", "props": {
        "headline": "云服务商发布季度业绩，企业订阅增长",
        "summary": "企业级订阅收入同比增长，管理层称续费率保持在较高水平。",
        "source": "示例财经", "url": "https://example.com/news/cloud-earnings",
        "category": "商业", "time": "2026-10-05 09:30"}},
    {"id": "b3", "component": "NewsItem", "props": {
        "headline": "新能源车企公布交付量，环比小幅回升",
        "summary": "交付量环比回升但同比承压，公司维持全年目标不变。",
        "source": "示例汽车", "url": "https://example.com/news/ev-delivery", "category": "商业"}},
]

BASELINE_ENTITY = [
    {"id": "root", "component": "Column", "props": {"children": ["entities"]}},
    {"id": "entities", "component": "Section", "props": {
        "title": "候选实体", "subtitle": "3 条 · 公开来源", "variant": "plain", "children": ["entityRow"]}},
    {"id": "entityRow", "component": "Row", "props": {"children": ["e1", "e2", "e3"], "gap": "m", "wrap": True}},
    {"id": "e1", "component": "EntityItem", "props": {
        "title": "智能猫砂盆（自动铲屎 / 自动封袋）",
        "subtitle": "多猫家庭免铲屎，客单价高、耗材复购可持续",
        "image": _ENTITY_IMAGE, "imageAlt": "智能猫砂盆缩略图",
        "attributes": [["平台", "TikTok Shop / 亚马逊"], ["价格带", "$300–500"], ["起订量", "需登录查看"]],
        "source": "来源：公开商品页", "children": ["el1"]}},
    {"id": "el1", "component": "Link", "props": {"label": "查看详情", "href": "https://example.com/item/litter-box"}},
    {"id": "e2", "component": "EntityItem", "props": {
        "title": "便携榨汁杯（USB 充电）", "subtitle": "轻小件、易物流，适合短视频带货",
        "image": _ENTITY_IMAGE, "imageAlt": "便携榨汁杯缩略图",
        "attributes": [["平台", "TikTok Shop"], ["价格带", "$12–20"], ["起订量", "未标注"]],
        "source": "来源：公开商品页", "children": ["el2"]}},
    {"id": "el2", "component": "Link", "props": {"label": "查看详情", "href": "https://example.com/item/blender"}},
    {"id": "e3", "component": "EntityItem", "props": {
        "title": "桌面空气净化器（小型）", "subtitle": "小空间刚需，滤芯耗材形成复购",
        "image": _ENTITY_IMAGE, "imageAlt": "桌面空气净化器缩略图",
        "attributes": [["平台", "亚马逊"], ["价格带", "$40–70"], ["起订量", "需登录查看"]],
        "source": "来源：公开商品页", "children": ["el3"]}},
    {"id": "el3", "component": "Link", "props": {"label": "查看详情", "href": "https://example.com/item/purifier"}},
]

BASELINE_TASK_OVERVIEW = [
    {"id": "root", "component": "Column", "props": {"children": ["summary", "priority", "list", "action"], "gap": "l"}},
    {"id": "summary", "component": "Row", "props": {"children": ["s1", "s2", "s3", "s4"], "gap": "m", "wrap": True}},
    {"id": "s1", "component": "Stat", "props": {"value": "12", "label": "待办任务", "hint": "本迭代"}},
    {"id": "s2", "component": "Stat", "props": {"value": "3", "label": "P0", "hint": "本周必须完成", "tone": "error"}},
    {"id": "s3", "component": "Stat", "props": {"value": "1", "label": "已逾期", "hint": "截至 10-06"}},
    {"id": "s4", "component": "Stat", "props": {"value": "2", "label": "本周到期", "hint": "10-06 ~ 10-12"}},
    {"id": "priority", "component": "Section", "props": {
        "title": "优先处理", "subtitle": "3 条", "variant": "plain", "icon": "zap", "children": ["priorityRow"]}},
    {"id": "priorityRow", "component": "Row", "props": {"children": ["p1", "p2", "p3"], "gap": "s", "wrap": True}},
    {"id": "p1", "component": "Chip", "props": {"label": "P0 · 修复登录超时", "tone": "error"}},
    {"id": "p2", "component": "Chip", "props": {"label": "P0 · 补齐 R0 候选截图", "tone": "error"}},
    {"id": "p3", "component": "Chip", "props": {"label": "P1 · R2 图标视觉验收", "tone": "primary"}},
    {"id": "list", "component": "Section", "props": {
        "title": "全部任务", "subtitle": "12 条 · 按截止排序", "variant": "plain", "children": ["tbl"]}},
    {"id": "tbl", "component": "DataTable", "props": {
        "caption": "共 12 条 · 此处示例 4 条",
        "columns": ["任务", "状态", "优先级", "截止"],
        "rows": [
            ["修复登录超时", "进行中", "P0", "10-06"],
            ["补齐 R0 候选截图", "待排期", "P0", "10-07"],
            ["R2 图标视觉验收", "待验收", "P1", "10-09"],
            ["整理过期需求", "待排期", "P2", "未标注"],
        ]}},
    {"id": "action", "component": "ChoiceGroup", "props": {
        "label": "接下来怎么推进？", "options": ["按优先级接着做", "先清掉 3 条 P0", "重新排期"],
        "mode": "single", "action": {"name": "choose_next"}}},
]

BASELINE_COMPARISON = [
    {"id": "root", "component": "Column", "props": {"children": ["stats", "tableSection", "choiceSection"]}},
    {"id": "stats", "component": "Row", "props": {"children": ["s1", "s2", "s3"], "gap": "l", "wrap": True}},
    {"id": "s1", "component": "Stat", "props": {"value": "3", "label": "候选方案", "hint": "本轮评估"}},
    {"id": "s2", "component": "Stat", "props": {"value": "$1.2k", "label": "月成本最低", "hint": "方案 A（口径：示例）"}},
    {"id": "s3", "component": "Stat", "props": {"value": "42 ms", "label": "最低延迟", "hint": "方案 C", "tone": "primary"}},
    {"id": "tableSection", "component": "Section", "props": {
        "title": "方案对比", "subtitle": "成本 / 延迟 / 运维", "variant": "plain", "icon": "trending-up", "children": ["tbl"]}},
    {"id": "tbl", "component": "DataTable", "props": {
        "caption": "数值为示例口径，用于固定对比样本",
        "columns": ["方案", "月成本", "延迟", "运维复杂度", "适用场景"],
        "rows": [
            ["方案 A", "$1.2k", "68 ms", "低", "小流量、快速上线"],
            ["方案 B", "$2.4k", "52 ms", "中", "均衡读写、可扩展"],
            ["方案 C", "$3.8k", "42 ms", "高", "低延迟、高并发"],
        ]}},
    {"id": "choiceSection", "component": "Section", "props": {
        "title": "选择部署方案", "subtitle": "单选，点一项即提交", "variant": "plain", "children": ["cg"]}},
    {"id": "cg", "component": "ChoiceGroup", "props": {
        "label": "在这三个方案里选一个", "options": ["方案 A", "方案 B", "方案 C"],
        "mode": "single", "action": {"name": "choose_deploy_plan"}}},
]

BASELINE_RADIX_TRIAL = [
    {"id": "root", "component": "Column", "props": {"children": ["intro", "open", "next", "multiSection"]}},
    {"id": "intro", "component": "Text", "props": {
        "text": "本 Sprint 有 8 项待收口，其中 5 项需要在真实生成场景中验证。", "variant": "body"}},
    {"id": "open", "component": "Section", "props": {
        "title": "未收口项", "subtitle": "按优先级梳理", "icon": "list", "children": ["tabs"]}},
    {"id": "tabs", "component": "Tabs", "props": {"titles": ["任务", "验收说明"], "children": ["table", "details"]}},
    {"id": "table", "component": "DataTable", "props": {
        "caption": "功能与验收重点",
        "columns": ["功能", "优先级", "主要卡点"],
        "rows": [
            ["新闻条目完整信息", "P0", "真实模型生成、原文链接与时间校验"],
            ["实体条目", "P0", "多条真实生成与窄宽明暗截图"],
            ["L2 提交型", "P0", "选择组完整提交流程验收"],
            ["构图质量", "P0", "固定场景下的真实生成对照"],
            ["表现力包", "P0", "用 Chip、Stat、DataTable 表达信息"],
            ["主题色回归", "P2", "多套主题在浅色与暗色下检查"],
            ["设计门槛", "P1", "补充可判断的生成结果规则"],
            ["总收口", "P1", "生成、提交、回放串成闭环"],
        ]}},
    {"id": "details", "component": "Text", "props": {
        "text": "使用方向键切换页签；选择下一步时，方向键仅移动焦点，按 Space 或 Enter 才提交。",
        "variant": "body"}},
    {"id": "next", "component": "Section", "props": {
        "title": "下一步先做哪个？", "subtitle": "点一项即可提交", "children": ["choices"]}},
    {"id": "choices", "component": "ChoiceGroup", "props": {
        "mode": "single",
        "options": [
            "先重启应用，用真实模型完成场景验收",
            "先补选择组的完整提交流程",
            "先补设计门槛与视觉回归",
            "继续完善主题与排版模板",
            "优先核查新闻链接与配图",
            "先整理演示与验收记录",
        ],
        "action": {"name": "choose_next_step"}}},
    {"id": "multiSection", "component": "Section", "props": {
        "title": "验收时关注什么？", "subtitle": "多选后确认提交", "children": ["multiChoices"]}},
    {"id": "multiChoices", "component": "ChoiceGroup", "props": {
        "mode": "multi", "options": ["键盘操作", "紧凑间距", "明暗配色"],
        "confirmLabel": "确认关注点", "action": {"name": "choose_review_focus"}}},
]

_BASELINES = {
    "news": BASELINE_NEWS,
    "entity": BASELINE_ENTITY,
    "task_overview": BASELINE_TASK_OVERVIEW,
    "comparison": BASELINE_COMPARISON,
    "radix_trial": BASELINE_RADIX_TRIAL,
}


def test_baselines_have_no_issues_at_all():
    """固定样本必须一条 issue 都没有——有命中就是阈值定错了，不要改样本。"""
    for name, components in _BASELINES.items():
        assert lint_surface(components) == [], f"基线样本被误报：{name}"



# ── 接线：render_ui 的生成期软门禁 ──────────────────────────────────────────

_CATALOG = "https://trilobite.app/catalogs/m3/v1"


def _render(tool, surface_id, messages, summary="演示"):
    return json.loads(tool.invoke({
        "surface_id": surface_id, "messages": messages, "summary": summary,
    }))


def test_render_ui_feeds_back_design_lint_without_blocking():
    """error 级问题回灌给模型，但界面照常产出（软门禁）。"""
    from tlb_agent.a2ui.tools import build_a2ui_tools

    tool = build_a2ui_tools("lint-wiring")[0]
    result = _render(tool, "lint_demo", [
        {"createSurface": {"surfaceId": "lint_demo", "catalogId": _CATALOG}},
        {"updateComponents": {"surfaceId": "lint_demo", "components": [
            {"id": "root", "component": "Column", "props": {"children": ["t"]}},
            {"id": "t", "component": "Text", "props": {"text": "详见 https://example.com/x"}},
        ]}},
    ])
    assert result["ok"] is True
    assert result["ui_surface"]["revision"] == 1
    assert {item["rule"] for item in result["design_lint"]} == {"L1"}
    assert all(item["suggestion"] for item in result["design_lint"])
    assert "retry_hint" in result


def test_render_ui_clean_surface_carries_no_lint_keys():
    from tlb_agent.a2ui.tools import build_a2ui_tools

    tool = build_a2ui_tools("lint-wiring-clean")[0]
    result = _render(tool, "lint_clean", [
        {"createSurface": {"surfaceId": "lint_clean", "catalogId": _CATALOG}},
        {"updateComponents": {"surfaceId": "lint_clean", "components": [
            {"id": "root", "component": "Column", "props": {"children": ["t"]}},
            {"id": "t", "component": "Text", "props": {"text": "一句话结论"}},
        ]}},
    ])
    assert result["ok"] is True
    assert "design_lint" not in result
    assert "warnings" not in result



# ── L7 提交型交互（REQ-104 / REQ-105）────────────────────────────────────────

def _choice(cid, name=None, action=None, mode="single", **extra):
    props = {"options": ["甲", "乙"], "mode": mode}
    if name:
        props["name"] = name
    if action:
        props["action"] = {"name": action}
    props.update(extra)
    return {"id": cid, "component": "ChoiceGroup", "props": props}


def _form(cid, children, action="answer", **extra):
    props = {"children": children, "action": {"name": action}}
    props.update(extra)
    return {"id": cid, "component": "Form", "props": props}


def test_l7_standalone_choice_without_action_is_error():
    """独立选择组没有 action = 一列点不动的选项：catalog 结构校验看不出，由 L7 拦。"""
    components = [_col(["cg"]), _choice("cg")]
    issues = _errors(components)
    assert _rules(issues) == {"L7"}
    assert "action" in issues[0]["suggestion"]


def test_l7_standalone_choice_with_action_is_clean():
    assert lint_surface([_col(["cg"]), _choice("cg", action="pick")]) == []


def test_l7_form_without_fields_is_error():
    components = [_col(["form"]), _form("form", ["t"]), _text("t", "只是一段说明")]
    assert _rules(_errors(components)) == {"L7"}


def test_l7_form_field_without_name_is_error():
    components = [_col(["form"]), _form("form", ["cg"]), _choice("cg")]
    issues = _errors(components)
    assert _rules(issues) == {"L7"}
    assert any("name" in item["message"] for item in issues)


def test_l7_form_duplicate_names_is_error():
    components = [
        _col(["form"]),
        _form("form", ["a", "b"], action="answer"),
        _choice("a", name="same"),
        _choice("b", name="same"),
    ]
    issues = _errors(components)
    assert _rules(issues) == {"L7"}
    assert any("同名" in item["message"] or "都叫" in item["message"] for item in issues)


def test_l7_form_field_with_action_is_warn_only():
    components = [
        _col(["form"]),
        _form("form", ["cg"], action="answer"),
        _choice("cg", name="one", action="pick"),
    ]
    assert _errors(components) == []
    assert _rules(_warns(components)) == {"L7"}


def test_l7_nested_form_is_error():
    components = [
        _col(["outer"]),
        _form("outer", ["inner"], action="outer_submit"),
        _form("inner", ["cg"], action="inner_submit"),
        _choice("cg", name="one"),
    ]
    assert _rules(_errors(components)) == {"L7"}


def test_l7_too_many_form_fields_is_warn():
    """字段数按整棵 Form 子树算：散在排版容器里的也算（直接子项数由 L3 另管）。"""
    boxes = ["b1", "b2", "b3"]
    components = [_col(["form"]), _form("form", boxes, action="answer")]
    for box in boxes:
        fields = [f"{box}_{index}" for index in range(3)]
        components.append(_col(fields, cid=box))
        components += [_choice(field_id, name=field_id) for field_id in fields]
    assert _errors(components) == []
    assert _rules(_warns(components)) == {"L7"}


def test_l7_canonical_form_shape_is_clean():
    """一次提交的规范形状：Form 带 action，字段带唯一 name、不带 action（含容器嵌套）。"""
    components = [
        _col(["form"]),
        _form("form", ["q1", "box"], action="choose_decisions", confirmLabel="提交"),
        _choice("q1", name="order_boundary"),
        _col(["q2"], cid="box"),
        _choice("q2", name="tabs"),
    ]
    assert lint_surface(components) == []



# ── L8 视觉锚点（REQ-110）───────────────────────────────────────────────────

def test_l8_grouped_sections_without_any_icon_is_warn():
    """有分组骨架却一处图标/图片都没有 = 界面退化成文档；给 warn，不拦产出。"""
    comps = [
        _col(["s1", "s2", "t3"]),
        {"id": "s1", "component": "Section", "props": {"title": "今天", "children": ["t1"]}},
        _text("t1", "甲"),
        {"id": "s2", "component": "Section", "props": {"title": "明天", "children": ["t2"]}},
        _text("t2", "乙"),
        _text("t3", "丙"),
    ]
    assert "L8" in _rules(_warns(comps))
    assert _errors(comps) == []


def test_l8_section_icon_satisfies_anchor():
    comps = [
        _col(["s1"]),
        {"id": "s1", "component": "Section", "props": {"title": "今天", "icon": "cloud", "children": ["t1"]}},
        _text("t1", "晴"),
    ]
    assert lint_surface(comps) == []


def test_l8_entry_image_satisfies_anchor():
    """条目自带的图也算视觉锚点：有缩略图的列表不是纯文字。"""
    comps = [
        _col(["s1"]),
        {"id": "s1", "component": "Section", "props": {"title": "候选", "children": ["e1"]}},
        {"id": "e1", "component": "EntityItem", "props": {"title": "实体", "image": "https://example.com/a.png"}},
    ]
    assert lint_surface(comps) == []


def test_l8_single_card_needs_no_icon():
    """单张卡片（一次确认 / 一条提示）不该被要求配图标。"""
    comps = [
        _col(["card"]),
        {"id": "card", "component": "Card", "props": {"children": ["t1"]}},
        _text("t1", "已保存"),
    ]
    assert lint_surface(comps) == []
