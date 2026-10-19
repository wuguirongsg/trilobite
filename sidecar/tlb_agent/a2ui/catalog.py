"""Material 3 组件目录（`trilobite.app/catalogs/m3/v1`）：白名单与属性约束。

这是 sidecar 校验器与前端 React 渲染器之间的**唯一契约来源**：新增或删除组件
必须同时改这里、`ui/src/components/a2ui/catalog/` 与设计文档 §4.2。

只声明"当前确实可渲染"的组件：feat-a2ui-renderer-core 的 10 个核心组件
（Text/Icon/Image/Divider/Row/Column/List/Card/Button/TextField）加 Tabs
（L1 本地切换的验收需要），以及 feat-a2ui-expression-pack 的 Chip / Stat / Section
（分类标签、关键指标、无边框分组）、Progress（进度）、DataTable（多字段对照表）
及 NewsItem（逐条来源的资讯条目）、Link（可点外链）、EntityItem（实体条目：缩略图 +
标题 + 属性行 + 来源 + 链接位；商品 / 房源 / 职位等共用同一形态，不让品类无限长出组件）
与 ChoiceGroup（选择组：单选 / 多选，把"需要用户确认或选择"做成可点选的界面，
复用 L2 提交通路，而不是让模型在正文里列选项、让用户手打回复）、
Form（表单容器：一屏有多个问题时，把字段收口成**一次**提交、只起一轮 run；REQ-105）。
声明了却渲染不出来的组件会让模型白写，因此不预声明；
Badge 与 Chip 视觉重叠，会让模型在两者之间二选一，先不声明——需要时用 Chip 代替。
Avatar 是「这是谁」的身份标记（人物 / 主体），与 EntityItem 的「一条可比对的条目」分工不同，
作为 feat-a2ui-expressive-tokens 的表达性小元素声明。
"""

from __future__ import annotations

from typing import Any

CATALOG_ID = "https://trilobite.app/catalogs/m3/v1"

# A2UI 协议版本（当前生产版本；单一 adapter 层，升级时只改此处）
PROTOCOL_VERSION = "v0.9.1"

# 10 个语义主题包（设计文档 §4.3.3）；surface 只能在白名单内选 1 个
THEME_PACKS: tuple[str, ...] = (
    "neutral",
    "editorial",
    "celebratory",
    "serious",
    "nature",
    "technical",
    "urgent",
    "playful",
    "calm",
    "premium",
)

# 图标白名单（lucide kebab-case 名称）；禁止模型编造图标名。
# 与前端 lucide-react 的对应关系由 tests/test_a2ui_contract.py 校验。
ICON_NAMES: frozenset[str] = frozenset({
    "arrow-left",
    "arrow-right",
    "book",
    "building",
    "calendar",
    "check",
    "chevron-down",
    "chevron-right",
    "clock",
    "cloud",
    "code",
    "copy",
    "download",
    "droplet",
    "edit",
    "external-link",
    "eye",
    "file",
    "folder",
    "heart",
    "info",
    "link",
    "list",
    "lock",
    "mail",
    "map-pin",
    "minus",
    "moon",
    "pause",
    "phone",
    "plane",
    "play",
    "plus",
    "refresh-cw",
    "search",
    "send",
    "settings",
    "share",
    "shield",
    "shopping-bag",
    "star",
    "sun",
    "tag",
    "terminal",
    "thermometer",
    "train",
    "trash",
    "trending-up",
    "upload",
    "user",
    "utensils",
    "wind",
    "x",
    "zap",
})

_GAP = ("none", "xs", "s", "m", "l", "xl")
_ALIGN = ("start", "center", "end", "stretch")
_DENSITY = ("compact", "standard", "comfortable")
_BUTTON_VARIANTS = ("primary", "tonal", "outline", "borderless")
_CARD_VARIANTS = ("elevated", "filled", "outlined")
_TEXT_INPUT_TYPES = ("text", "number", "date")
# 强调色预算：语义 tone 用色角色表达，不暴露任意颜色值（模型不能写死色号）
_TONES = ("neutral", "primary", "secondary", "tertiary", "error")

# 图片形状与占宽：两者都不给时保持"原始比例 + 撑满"（旧快照行为不变）
_IMAGE_RATIOS = ("auto", "1:1", "4:3", "16:9", "3:4")
_IMAGE_SIZES = ("s", "m", "l", "full")

# 组件规格：props 为属性白名单（未列出的属性一律拒绝）。
_COMPONENTS: dict[str, dict[str, Any]] = {
    "Text": {
        "children": (),
        "props": {
            # REQ-111：text 支持 {"path": "/..."} 绑定。L1 本地动作（kind=local）改的是
            # dataModel，若展示型组件不能绑定，改完就没有任何可见效果——机制通了但用户
            # 看不到，等于没做。字符串字面量仍受 maxLength 约束。
            # REQ-114：text 也支持远端只读绑定 {"source": "https://…", "select": "/a/b"}，
            # 用于"整段数据来自一次查询"的场合（如查询结果摘要）；本地绑定 {path} 不变。
            "text": {"type": "databinding", "required": True, "maxLength": 4000},
            "variant": {"type": "enum", "values": ["body", "title", "headline", "label"]},        },
    },
    "Icon": {
        "children": (),
        "props": {
            "name": {"type": "enum", "required": True, "values": sorted(ICON_NAMES)},
            "size": {"type": "enum", "values": ["s", "m", "l"]},
        },
    },
    "Image": {
        "children": (),
        "props": {
            "src": {"type": "string", "required": True, "maxLength": 2000},
            "alt": {"type": "string", "maxLength": 300},
            # 2026-10-02 电商样本教训：没有尺寸语义时，模型只能给出一张"整幅大图"，
            # 一条商品卡被一张图占掉半屏。ratio 管形状，size 管占宽；都不给 = 保持旧行为。
            "ratio": {"type": "enum", "values": list(_IMAGE_RATIOS)},
            "size": {"type": "enum", "values": list(_IMAGE_SIZES)},
        },
    },
    "Divider": {"children": (), "props": {}},
    "Row": {
        "children": ("children",),
        "props": {
            "children": {"type": "childlist", "required": True},
            "gap": {"type": "enum", "values": list(_GAP)},
            "align": {"type": "enum", "values": list(_ALIGN)},
            "wrap": {"type": "bool"},
            "layout": {"type": "enum", "values": ["two", "three", "metrics"]},
        },
    },
    "Column": {
        "children": ("children",),
        "props": {
            "children": {"type": "childlist", "required": True},
            "gap": {"type": "enum", "values": list(_GAP)},
            "align": {"type": "enum", "values": list(_ALIGN)},
        },
    },
    "List": {
        "children": ("children",),
        "props": {
            "children": {"type": "childlist", "required": True},
            "density": {"type": "enum", "values": list(_DENSITY)},
        },
    },
    "Card": {
        "children": ("children",),
        "props": {
            "children": {"type": "childlist", "required": True},
            "variant": {"type": "enum", "values": list(_CARD_VARIANTS)},
            "title": {"type": "string", "maxLength": 120},
            # 标题前的图标：让一张卡片第一眼能"被认出是什么"，而不只是读一行字。
            # 视觉锚点必须有骨架组件承载——Icon 作为独立节点只能并列摆放，挂不到标题上。
            "icon": {"type": "enum", "values": sorted(ICON_NAMES)},
        },
    },
    "Button": {
        "children": (),
        "props": {
            "label": {"type": "string", "required": True, "maxLength": 60},
            "variant": {"type": "enum", "values": list(_BUTTON_VARIANTS)},
            "icon": {"type": "enum", "values": sorted(ICON_NAMES)},
            # action 是交互入口，两种形态（REQ-106）：
            # - 提交型（默认，kind=submit）：必须带 name，点击产生一次可见提交、起一轮 run；
            # - 本地型（kind=local）：不带 name/context，只在前端改本卡 dataModel，
            #   不提交、不进上下文、不花 token。适合翻多步表单、展开折叠、本地切换视图。
            "action": {"type": "action"},
        },
    },
    "TextField": {
        "children": (),
        "props": {
            "label": {"type": "string", "maxLength": 80},
            "value": {"type": "binding"},
            "placeholder": {"type": "string", "maxLength": 120},
            "inputType": {"type": "enum", "values": list(_TEXT_INPUT_TYPES)},
            "required": {"type": "bool"},
            # 表单字段名（REQ-105）：放进 Form 时提交的 context 键名，语义同 ChoiceGroup.name。
            "name": {"type": "string", "minLength": 1, "maxLength": 40},
        },
    },
    "Tabs": {
        "children": ("children",),
        "props": {
            "titles": {"type": "stringlist", "required": True, "maxItems": 8, "maxLength": 40},
            "children": {"type": "childlist", "required": True},
            "selected": {"type": "int", "min": 0, "max": 7},
        },
    },
    # 表现力包：让模型有「分类 / 指标 / 分组」的手段，而不是只能拿文字与分隔线拼
    "Chip": {
        "children": (),
        "props": {
            "label": {"type": "string", "required": True, "maxLength": 40},
            "icon": {"type": "enum", "values": sorted(ICON_NAMES)},
            "tone": {"type": "enum", "values": list(_TONES)},
        },
    },
    "Stat": {
        "children": (),
        "props": {
            # REQ-114：value 支持远端只读绑定 {"source": "https://…", "select": "/a/b"}。
            # 字面量仍受 40 字符上限；取数形态由运行时决定长度，校验只保证形状有界。
            "value": {"type": "databinding", "required": True, "maxLength": 40},
            "label": {"type": "string", "required": True, "maxLength": 40},
            "hint": {"type": "string", "maxLength": 80},
            "tone": {"type": "enum", "values": list(_TONES)},
            # 指标前的图标：一排数字里，图标是最省字的"这列是什么"。
            "icon": {"type": "enum", "values": sorted(ICON_NAMES)},
        },
    },
    "Section": {
        "children": ("children",),
        "props": {
            "children": {"type": "childlist", "required": True},
            "title": {"type": "string", "maxLength": 120},
            "subtitle": {"type": "string", "maxLength": 200},
            "variant": {"type": "enum", "values": ["plain", "editorial"]},
            "accent": {"type": "enum", "values": ["primary", "secondary", "warning", "danger"]},
            # 分组标题的图标：界面骨架靠它区分层级，而不是靠加粗。
            "icon": {"type": "enum", "values": sorted(ICON_NAMES)},
        },
    },
    "NewsItem": {
        "children": (),
        "props": {
            "headline": {"type": "string", "required": True, "minLength": 1, "maxLength": 160},
            "summary": {"type": "string", "required": True, "minLength": 1, "maxLength": 400},
            "source": {"type": "string", "required": True, "minLength": 1, "maxLength": 80},
            "url": {"type": "url", "required": True, "maxLength": 2000},
            "imageUrl": {"type": "url", "maxLength": 2000},
            "imageAlt": {"type": "string", "maxLength": 160},
            "category": {"type": "string", "maxLength": 40},
            "time": {"type": "string", "maxLength": 40},
            "prominence": {"type": "enum", "values": ["lead", "standard"]},
        },
    },
    "Progress": {
        "children": (),
        "props": {
            # 不给 value = 不确定进度（脉冲）；给了就是 0~100 的确定进度
            "value": {"type": "int", "min": 0, "max": 100},
            "label": {"type": "string", "maxLength": 60},
            "variant": {"type": "enum", "values": ["linear", "circular"]},
            "tone": {"type": "enum", "values": list(_TONES)},
        },
    },
    "DataTable": {
        "children": (),
        "props": {
            "columns": {"type": "stringlist", "required": True, "maxItems": 6, "maxLength": 24},
            # rows 是有界二维字符串表（新属性类型）：行数/列数/单元格长度三重封顶。
            # 刻意不要求「单元格数 == columns 数」——模型少写一格时前端按 columns 取用、
            # 缺列留空，比整块界面被拒更划算；契约层只保证形状有界。
            "rows": {"type": "databinding", "required": True, "maxRows": 30, "maxColumns": 6, "maxLength": 80},
            "caption": {"type": "string", "maxLength": 120},
        },
    },
    # 实体条目：把「一条有图、有属性、有出处的条目」做成受控形态。
    # 新闻有 NewsItem；商品 / 房源 / 职位 / 课程共用 EntityItem——品类无限、形态有限，
    # 不为每个品类新增语义组件（首个真实样本：2026-10-02 电商选品）。
    "EntityItem": {
        "children": ("children",),
        "props": {
            "title": {"type": "string", "required": True, "minLength": 1, "maxLength": 160},
            "subtitle": {"type": "string", "maxLength": 200},
            "image": {"type": "url", "maxLength": 2000},
            "imageAlt": {"type": "string", "maxLength": 160},
            # attributes 复用有界二维表（label / value 两列）：价格、起订量、规格、参数。
            # 拿不到的数据写「需登录查看」这类事实即可，不要编造数值。
            "attributes": {"type": "rows", "maxRows": 6, "maxColumns": 2, "maxLength": 60},
            "source": {"type": "string", "maxLength": 80},
            "prominence": {"type": "enum", "values": ["lead", "standard"]},
            # 链接位：通常放一个 Link（查看详情 / 原文），也可放 Chip、Button
            "children": {"type": "childlist"},
        },
    },
    "Link": {
        "children": (),
        "props": {
            "label": {"type": "string", "required": True, "minLength": 1, "maxLength": 60},
            "href": {"type": "url", "required": True, "maxLength": 2000},
            "icon": {"type": "enum", "values": sorted(ICON_NAMES)},
        },
    },
    # 头像：人物 / 主体的小型身份标记（发言人、来源方、参与者）。
    # 与 EntityItem 的分工：EntityItem 是「一条可比对的条目」，Avatar 只回答「这是谁」，
    # 尺寸固定在小元素档位，不承载正文。name 必填——它同时是首字兜底的来源与无障碍标签。
    # src 没有时退回姓名首字，所以"拿不到头像图"不该成为不写这个组件的理由。
    "Avatar": {
        "children": (),
        "props": {
            "name": {"type": "string", "required": True, "minLength": 1, "maxLength": 40},
            "src": {"type": "url", "maxLength": 2000},
            "alt": {"type": "string", "maxLength": 160},
            "size": {"type": "enum", "values": ["s", "m", "l"]},
        },
    },
    # 选择组：把"需要用户选一个 / 选几个"做成真界面，而不是让模型在正文里列
    # (a)(b)(c) 再让用户手打回复。复用 L2 的 action 通路，**不新增协议字段**：
    #   submit="confirm"（默认）——点某一项只选中，点确认按钮才提交，context 注入 selected=<该项文本>；
    #   submit="instant"——点某一项即提交（旧行为，只有 mode="single" 可用）；
    #   mode="multi"——勾选若干项后点 confirmLabel 提交，context 注入 selected=[...]。
    # 用户选中的内容由前端渲染器在提交时注入 action.context（模型只需给 action.name），
    # 所以 options 只声明"可选项文本"，提交值即被选中的文本本身。
    #
    # 2026-10-17（REQ-104）：单选原来是"点某一项即提交"，一屏三个问题就变成三次提交、
    # 三轮 run，误点与改主意都来不及；默认改为显式确认，"一点即走"要显式写 submit="instant"。
    # 与 Form 的分工（REQ-105）：放进 Form 里时不要给 action（那一组不再是独立提交点），
    # 改由 Form 的 name + 一次提交收口；独立使用时必须有 action——这条由 design-lint L7 守，
    # 因为 action 现在可以是可选属性，结构校验看不出"没 action 的独立选择组点不动"。
    "ChoiceGroup": {
        "children": (),
        "props": {
            "label": {"type": "string", "maxLength": 200},
            "options": {"type": "stringlist", "required": True, "maxItems": 6, "maxLength": 60},
            "selected": {"type": "string", "maxLength": 60},
            "descriptions": {"type": "stringlist", "maxItems": 6, "maxLength": 100},
            "metrics": {"type": "rows", "maxRows": 6, "maxColumns": 2, "maxLength": 40},
            "variant": {"type": "enum", "values": ["plain", "matrix"]},
            "mode": {"type": "enum", "values": ["single", "multi"]},
            "submit": {"type": "enum", "values": ["confirm", "instant"]},
            # 表单字段名：放进 Form 时它就是提交 context 的键名（1~40 字符 = 提交期 MAX_CONTEXT_KEY_LEN）
            "name": {"type": "string", "minLength": 1, "maxLength": 40},
            # action 是**独立**提交入口：单独使用时必填（没有它的选择组是一列点不动的选项）；
            # 放进 Form 里由表单统一提交，此时不要再给（lint 会提醒"写了也会被忽略"）。
            "action": {"type": "action"},
            "confirmLabel": {"type": "string", "maxLength": 40},
            "tone": {"type": "enum", "values": list(_TONES)},
        },
    },
    # 表单容器（REQ-105）：一次交互回答**多个**问题，只提交一次、只起一轮 run。
    # 动机（2026-10-17 用户反馈）：一屏三个问题时，三个各自提交的选择组 = 用户点三次、
    # 模型收到三轮不完整答案。Form 把子树里的字段（ChoiceGroup / TextField）收口成一次提交：
    #   context = {...Form.action.context, ...{字段 name: 该字段的答案}}（答案覆盖同名基线键）。
    # children 可以是字段，也可以是 Column / Card 等排版容器——字段用 React Context 注册进
    # 所在表单，所以不必是直接子节点；未作答的字段不进 context（模型看得到缺了哪些键）。
    # 字段不再有自己的提交入口：一律不要再给它们 action。
    "Form": {
        "children": ("children",),
        "props": {
            "children": {"type": "childlist", "required": True},
            "action": {"type": "action", "required": True},
            "confirmLabel": {"type": "string", "maxLength": 40},
        },
    },
}

# 通用可选属性：不属于任何单个组件，但对所有组件都成立。单独一张表而不是复制进
# 每个组件的 props，是为了提示词只讲一次、schema 也只暴露一处。
COMMON_PROPS: dict[str, dict[str, Any]] = {
    # 条件渲染（REQ-112）：字面量 bool 或 {"path": "/x"}；为假时该组件及其子树不渲染。
    # 刻意只做真值判断——一旦支持 gt / in / 函数调用，A2UI 就变成小脚本语言，
    # validator、lint、提示词都要跟着膨胀，而它换来的能力基本能用 Tabs 覆盖。
    "visible": {"type": "boolbinding"},
}

COMPONENTS: dict[str, dict[str, Any]] = _COMPONENTS

LIMITS: dict[str, int] = {
    "max_messages_per_call": 40,
    "max_components_per_call": 60,
    "max_components_per_surface": 200,
    "max_depth": 20,
    "max_bytes": 262144,
    "max_surfaces_per_conversation": 8,
    "max_data_model_bytes": 65536,
}


def component_names() -> tuple[str, ...]:
    return tuple(COMPONENTS)


def catalog_schema() -> dict[str, Any]:
    """返回机器可读的目录契约（前端注册表与外部工具可据此对齐）。"""
    return {
        "catalogId": CATALOG_ID,
        "protocolVersion": PROTOCOL_VERSION,
        "components": {
            name: {
                "props": spec["props"],
                "childProps": list(spec.get("children") or ()),
            }
            for name, spec in COMPONENTS.items()
        },
        # 对所有组件都成立的可选属性（REQ-112：visible 条件渲染）
        "commonProps": COMMON_PROPS,
        "themePacks": list(THEME_PACKS),
        "icons": sorted(ICON_NAMES),
        "limits": LIMITS,
    }


def catalog_summary() -> str:
    """给提示词/技能用的一行式目录摘要（有界，不含完整 schema）。"""
    parts = []
    for name, spec in COMPONENTS.items():
        props = ", ".join(spec["props"]) or "-"
        parts.append(f"{name}({props})")
    return "；".join(parts)


def _prop_token(key: str, spec: dict[str, Any]) -> str:
    """把一条属性规格压成提示词可读的短标记（枚举展开、图标枚举收敛成占位）。"""
    kind = spec.get("type")
    if kind == "enum":
        values = list(spec.get("values") or [])
        text = "图标名" if values == sorted(ICON_NAMES) else "|".join(map(str, values))
    elif kind == "bool":
        text = "bool"
    elif kind == "int":
        text = "int"
    elif kind == "stringlist":
        text = "str[]"
    elif kind == "rows":
        text = "str[][]"
    elif kind == "childlist":
        text = "id[]"
    elif kind == "binding":
        text = "str|{path}"
    elif kind == "boolbinding":
        # REQ-112：开关型绑定（visible）只认布尔字面量或 path 绑定
        text = "bool|{path}"
    elif kind == "databinding":
        # REQ-114：本地绑定或远端只读取数；远端形态不发起 run
        text = "str|{path}|{source,select}"
    elif kind == "action":
        text = "{name,context}|{kind:local,op,path,value}"
    elif kind == "url":
        text = "http(s)URL"
    else:
        text = "str"
    return f"{key}:{text}" + ("!" if spec.get("required") else "")


def catalog_prompt_block() -> str:
    """提示词用的组件与图标清单，**由契约生成**。

    2026-10-01 实机教训：这份清单原来是手写在 `render_ui` 的工具描述里的。新增组件
    （Chip / Stat / Section）后没人记得同步——契约声明了、校验器也认，但模型根本不知道
    它们存在，于是继续拿文字硬拼。凡是"契约里有、提示词里没有"的清单，都必须生成而非手写。
    """
    components = "；".join(
        f"{name}({', '.join(_prop_token(key, item) for key, item in spec['props'].items())})"
        for name, spec in COMPONENTS.items()
    )
    return (
        f"组件（属性名后带 ! 为必填）：{components}。"
        "所有组件可选 visible(bool 或 {path})：为假时整个子树不渲染，缺省视为显示——"
        "展开/折叠用 Button 的 local toggle 配 visible；多步向导用 Tabs，不要拿 visible 拼条件。"
        f"图标名只能取：{', '.join(sorted(ICON_NAMES))}"
    )
