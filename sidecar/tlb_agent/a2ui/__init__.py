"""A2UI（Agent-to-UI）契约层：catalog、envelope 校验、surface store 与 render_ui 工具。

设计来源：`docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md`（I1 = feat-a2ui-contract）。
只实现设计文档 §2 确定的消息子集，版本号集中在 catalog.PROTOCOL_VERSION。
"""

from tlb_agent.a2ui.catalog import (
    CATALOG_ID,
    COMPONENTS,
    ICON_NAMES,
    LIMITS,
    PROTOCOL_VERSION,
    THEME_PACKS,
    catalog_schema,
    catalog_summary,
)
from tlb_agent.a2ui.envelope import MESSAGE_KINDS, message_kind, validate_envelope
from tlb_agent.a2ui.store import SurfaceStore
from tlb_agent.a2ui.tools import A2UI_CATALOG_TOOLS, a2ui_enabled, build_a2ui_tools
from tlb_agent.a2ui.validator import apply_messages

__all__ = [
    "CATALOG_ID",
    "COMPONENTS",
    "ICON_NAMES",
    "LIMITS",
    "PROTOCOL_VERSION",
    "THEME_PACKS",
    "MESSAGE_KINDS",
    "A2UI_CATALOG_TOOLS",
    "SurfaceStore",
    "a2ui_enabled",
    "apply_messages",
    "build_a2ui_tools",
    "catalog_schema",
    "catalog_summary",
    "message_kind",
    "validate_envelope",
]
