from inknote_agent.tools.handwriting import A4_H, LayoutEngine


def test_infographic_layout_places_cards_and_steps_in_named_regions():
    engine = LayoutEngine()
    strokes, height = engine.layout_all([
        {
            "type": "hero",
            "id": "cover",
            "title": "建立知识系统",
            "subtitle": "让信息变成可复用的行动",
            "badges": ["本地优先", "长期沉淀"],
        },
        {
            "type": "card_grid",
            "id": "capabilities",
            "columns": 3,
            "cards": [
                {"id": "link", "title": "连接", "text": "关联相关概念"},
                {"id": "frame", "title": "框架", "text": "提炼方法结构"},
                {"id": "apply", "title": "应用", "text": "支持下一次行动"},
            ],
        },
        {
            "type": "process",
            "id": "workflow",
            "steps": [
                {"id": "capture", "title": "捕捉", "text": "记录输入"},
                {"id": "organize", "title": "整理", "text": "提炼重点"},
                {"id": "reuse", "title": "复用", "text": "用于输出"},
            ],
        },
    ])

    assert height >= A4_H
    assert {"cover", "capabilities", "link", "frame", "apply", "workflow", "capture", "organize", "reuse"} <= engine.anchors.keys()

    # 同一网格行的卡片共享顶边，横向流程包含两个自动连接箭头。
    assert engine.anchors["link"]["y"] == engine.anchors["frame"]["y"] == engine.anchors["apply"]["y"]
    assert sum(stroke["tool"] == "arrow" for stroke in strokes) == 2

    # 未显式指定颜色时，整页使用 violet 的同色系，而不是绿橙蓝等随机跳色。
    card_borders = [
        stroke["borderColor"]
        for stroke in strokes
        if stroke["tool"] == "rectangle" and stroke["points"][0]["y"] == engine.anchors["link"]["y"]
    ]
    assert set(card_borders) <= {"#6746d8", "#7d62df", "#957ee5", "#ac9ae9"}

    # 图标、标题与正文均应计入卡片高度；正文文本框不能退化为约 20px 的裁切区域。
    body = next(stroke for stroke in strokes if stroke.get("text") == "关联相关概念")
    assert body["box"]["height"] >= 25
    title = next(stroke for stroke in strokes if stroke.get("text") == "建立知识系统")
    section = next(stroke for stroke in strokes if stroke.get("text") == "连接")
    assert title["fontFamily"] == "ZCOOL KuaiLe"
    assert section["fontFamily"] == "Ma Shan Zheng"
    assert body["fontFamily"] == "ZCOOL XiaoWei"


def test_feature_panel_creates_asymmetric_nested_regions_without_coordinates():
    engine = LayoutEngine()
    _, height = engine.layout_all([
        {
            "type": "feature_panel",
            "id": "features",
            "number": 3,
            "title": "核心特点",
            "left": {"items": [
                {"id": "markdown", "icon": "📄", "title": "Markdown", "text": "长期可迁移"},
                {"id": "links", "icon": "🔗", "title": "双向链接", "text": "连接知识网络"},
                {"id": "local", "icon": "📁", "title": "本地优先", "text": "资料属于自己"},
            ]},
            "right": {"id": "preview", "title": "GRAPH VIEW", "placeholder": "知识图谱"},
        },
    ])

    assert height >= A4_H
    assert {"features", "markdown", "links", "local", "preview"} <= engine.anchors.keys()
    assert engine.anchors["markdown"]["x"] < engine.anchors["preview"]["x"]
    assert engine.anchors["preview"]["h"] > engine.anchors["markdown"]["h"]
    assert engine.anchors["markdown"]["y"] < engine.anchors["links"]["y"] < engine.anchors["local"]["y"]


def test_panel_supports_recursive_asymmetric_row_and_grid_layouts():
    engine = LayoutEngine()
    _, height = engine.layout_all([{
        "type": "panel", "id": "root", "layout": "row", "ratios": [1.2, 0.8], "children": [
            {"type": "panel", "id": "left", "layout": "grid", "columns": 2, "children": [
                {"type": "card", "id": "a", "title": "A", "text": "第一张卡"},
                {"type": "card", "id": "b", "title": "B", "text": "第二张卡"},
                {"type": "card", "id": "c", "title": "C", "text": "第三张卡"},
            ]},
            {"type": "panel", "id": "right", "layout": "column", "children": [
                {"type": "media", "id": "image", "placeholder": "图谱", "minHeight": 240},
                {"type": "text", "id": "caption", "text": "这是媒体说明。"},
            ]},
        ],
    }])

    assert height >= A4_H
    assert {"root", "left", "right", "a", "b", "c", "image", "caption"} <= engine.anchors.keys()
    assert engine.anchors["left"]["x"] < engine.anchors["right"]["x"]
    assert engine.anchors["a"]["y"] == engine.anchors["b"]["y"]
    assert engine.anchors["c"]["y"] > engine.anchors["a"]["y"]
