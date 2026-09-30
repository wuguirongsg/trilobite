"""Material 3 组件目录（`trilobite.app/catalogs/m3/v1`）：白名单与属性约束。

这是 sidecar 校验器与前端 React 渲染器之间的**唯一契约来源**：新增或删除组件
必须同时改这里、`ui/src/components/a2ui/catalog/` 与设计文档 §4.2。

只声明"当前确实可渲染"的组件：feat-a2ui-renderer-core 的 10 个核心组件
（Text/Icon/Image/Divider/Row/Column/List/Card/Button/TextField）加 Tabs
（L1 本地切换的验收需要）。声明了却渲染不出来的组件会让模型白写，因此不预声明。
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
    "calendar",
    "check",
    "chevron-down",
    "chevron-right",
    "clock",
    "code",
    "copy",
    "download",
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
    "play",
    "plus",
    "refresh-cw",
    "search",
    "send",
    "settings",
    "share",
    "shield",
    "star",
    "sun",
    "tag",
    "terminal",
    "trash",
    "upload",
    "user",
    "x",
    "zap",
})

_GAP = ("none", "xs", "s", "m", "l", "xl")
_ALIGN = ("start", "center", "end", "stretch")
_DENSITY = ("compact", "standard", "comfortable")
_BUTTON_VARIANTS = ("primary", "tonal", "outline", "borderless")
_CARD_VARIANTS = ("elevated", "filled", "outlined")
_TEXT_INPUT_TYPES = ("text", "number", "date")

# 组件规格：props 为属性白名单（未列出的属性一律拒绝）。
_COMPONENTS: dict[str, dict[str, Any]] = {
    "Text": {
        "children": (),
        "props": {
            "text": {"type": "string", "required": True, "maxLength": 4000},
            "variant": {"type": "enum", "values": ["body", "title", "headline", "label"]},
        },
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
        },
    },
    "Button": {
        "children": (),
        "props": {
            "label": {"type": "string", "required": True, "maxLength": 60},
            "variant": {"type": "enum", "values": list(_BUTTON_VARIANTS)},
            "icon": {"type": "enum", "values": sorted(ICON_NAMES)},
            # action 是 L2 提交型的唯一入口，必须带 name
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
