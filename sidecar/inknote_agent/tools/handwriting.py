"""手写笔记生成工具 — Agent 语义布局引擎。

LLM 输出语义化布局描述 → Python 引擎计算坐标 → AnnotationDocument (JSON + SVG) → 手写笔记文件。

不需要 LLM 生成任何像素坐标，所有布局均由 LayoutEngine 自动计算。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import urllib.request
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from langchain_core.tools import tool

from inknote_agent.core import host_client

# ─── Canvas constants ─────────────────────────────────────────────────────────

CANVAS_W = 794           # A4 宽度（px）
MARGIN_L = 60
MARGIN_R = 60
CONTENT_W = CANVAS_W - MARGIN_L - MARGIN_R   # 674
A4_H = 1123              # 最小画布高度

# ─── Typography ───────────────────────────────────────────────────────────────

# 注意：这里只写单一字体名，不写完整 fallback stack。
# 前端的 handwritingFontFamily() 会自动追加完整的 CJK/Latin 手写字体 fallback。
# 写完整 stack 会导致前端 cssFontFamily() 识别为「已包含逗号」直接原样返回，
# 使字体选择器无法生效。
FONT_HW_CJK = "Ma Shan Zheng"   # CJK 首选手写体（前端自动补全 fallback）
FONT_HW_LATIN = "Caveat"        # 拉丁首选手写体（前端自动补全 fallback）
FONT_HW = FONT_HW_LATIN

# ─── Colors ───────────────────────────────────────────────────────────────────

C: dict[str, str] = {
    "ink":    "#2d2a1f",
    "accent": "#1a6b3a",
    "blue":   "#1a4fa0",
    "red":    "#c0392b",
    "orange": "#d97706",
    "purple": "#7c3aed",
    "pink":   "#be185d",
    "teal":   "#0f766e",
    "gray":   "#666666",
    "lgray":  "#aaaaaa",
}

# 荧光高亮配色：(背景色, 文字色)
_HIGHLIGHT_COLORS: dict[str, tuple[str, str]] = {
    "yellow": ("#fef08a", "#92400e"),
    "green":  ("#bbf7d0", "#15803d"),
    "pink":   ("#fce7f3", "#be185d"),
    "blue":   ("#bfdbfe", "#1e40af"),
    "orange": ("#fed7aa", "#c2410c"),
    "purple": ("#ede9fe", "#6d28d9"),
}

# 每张视觉笔记只选一套同色系，不在同一页随机轮换彩虹色。
_THEMES: dict[str, dict[str, object]] = {
    "violet": {
        "ink": "#29233d", "primary": "#6746d8", "surface": "#fbfaff", "hero": "#f1edff",
        "section": "#f6f3ff", "accents": ["#6746d8", "#7d62df", "#957ee5", "#ac9ae9"],
    },
    "ocean": {
        "ink": "#163341", "primary": "#147d92", "surface": "#f9fdfe", "hero": "#e7f7fa",
        "section": "#eefbfd", "accents": ["#147d92", "#2e91a4", "#59a9b7", "#82bfca"],
    },
    "warm": {
        "ink": "#3c2a22", "primary": "#bd5b42", "surface": "#fffdf9", "hero": "#fff1e8",
        "section": "#fff7f1", "accents": ["#bd5b42", "#ce735a", "#dc8d73", "#e8a990"],
    },
}

# 角色字体全部对应随应用打包的开源字体；显式 fontFamily 仍优先，供用户指定时覆盖。
_FONT_SCHEMES: dict[str, dict[str, str]] = {
    "mixed": {"display": "ZCOOL KuaiLe", "section": "Ma Shan Zheng", "body": "ZCOOL XiaoWei", "label": "Caveat"},
    "playful": {"display": "ZCOOL KuaiLe", "section": "ZCOOL KuaiLe", "body": "Ma Shan Zheng", "label": "Caveat"},
    "editorial": {"display": "ZCOOL XiaoWei", "section": "ZCOOL XiaoWei", "body": "Ma Shan Zheng", "label": "Caveat"},
}

# 字号别名
_SIZE_MAP: dict[str, int] = {
    "xs": 14, "sm": 16, "md": 20, "lg": 24, "xl": 30,
}


def _resolve_color(color: str | None, default: str = "") -> str:
    """将颜色名称解析为 hex；透传 hex；返回 default 如果为空。"""
    if not color:
        return default or C["ink"]
    return C.get(color, color)


def _has_cjk(text: object) -> bool:
    return any("\u3400" <= ch <= "\u9fff" for ch in str(text))


# 用户/LLM 常用中文名 → 系统/内置字体族名
_FONT_ALIASES: dict[str, str] = {
    "娃娃体": "Wawati SC",
    "娃娃体-简": "Wawati SC",
    "娃娃体-繁": "Wawati TC",
    "马善政": "Ma Shan Zheng",
    "行楷": "STXingkai",
    "华文行楷": "STXingkai",
    "楷体": "Kaiti SC",
    "手札体": "Hannotate SC",
    "翩翩体": "HanziPen SC",
    "caveat": "Caveat",
    "ma shan zheng": "Ma Shan Zheng",
}

# ─── Tabler 图标 ──────────────────────────────────────────────────────────────

_TABLER_ICON_CATALOG = Path(__file__).resolve().parents[1] / "resources" / "handwriting-icons.json"
_EMOJI_ICON_ALIASES = {
    "🔗": "link", "🧠": "brain", "✦": "sparkles", "📄": "file-text", "📁": "folder",
    "🧩": "puzzle", "💡": "bulb", "✅": "circle-check", "🎯": "target-arrow",
    "📊": "chart-bar", "📝": "notes", "🚀": "rocket", "⏱": "clock",
}


@lru_cache(maxsize=1)
def _tabler_icon_bodies() -> dict[str, str]:
    """读取与前端共用的精选 Tabler SVG 图标目录。"""
    try:
        payload = json.loads(_TABLER_ICON_CATALOG.read_text(encoding="utf-8"))
        return {str(icon["name"]): str(icon["svg"]) for icon in payload.get("icons", [])}
    except (OSError, ValueError, KeyError):
        return {}


def _tabler_icon_src(name: object, color: str) -> str:
    """将语义图标名转换成可在 AnnotationDocument 中持久化的本地 data URL。"""
    requested = str(name or "").strip().lower()
    requested = _EMOJI_ICON_ALIASES.get(requested, requested)
    bodies = _tabler_icon_bodies()
    body = bodies.get(requested) or bodies.get("circle-dot", "")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )
    return f"data:image/svg+xml;charset=utf-8,{quote(svg, safe='')}"


def _normalize_font_family(name: object | None) -> str | None:
    if name is None:
        return None
    raw = str(name).strip()
    if not raw:
        return None
    return _FONT_ALIASES.get(raw) or _FONT_ALIASES.get(raw.lower()) or raw


def _font_for_text(text: object, explicit: str | None = None) -> str:
    normalized = _normalize_font_family(explicit)
    if normalized:
        return normalized
    return FONT_HW_CJK if _has_cjk(text) else FONT_HW_LATIN


def _apply_default_font(items: list[dict], font_family: str | None) -> list[dict]:
    """规范化 fontFamily，并给未指定的文字元素填入整篇默认字体（含 columns 子项）。"""
    default_ff = _normalize_font_family(font_family)

    def walk(nodes: list[dict]) -> None:
        for node in nodes:
            if not isinstance(node, dict):
                continue
            explicit = node.get("fontFamily") or node.get("font_family")
            if explicit:
                node["fontFamily"] = _normalize_font_family(explicit)
            elif default_ff:
                node["fontFamily"] = default_ff
            cols = node.get("columns")
            if isinstance(cols, list):
                for col in cols:
                    if isinstance(col, dict):
                        col_ff = col.get("fontFamily") or col.get("font_family")
                        if col_ff:
                            col["fontFamily"] = _normalize_font_family(col_ff)
                        elif default_ff:
                            col["fontFamily"] = default_ff
                        sub = col.get("items")
                        if isinstance(sub, list):
                            walk(sub)

    walk(items)
    return items


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _new_id() -> str:
    return f"ann-{uuid.uuid4().hex[:16]}"


def _vault_path() -> Path:
    from inknote_agent.core.settings import AgentSettings
    s = AgentSettings()
    if not s.inknote_vault_path:
        raise ValueError("vault path 未配置")
    return Path(s.inknote_vault_path).resolve()


def _slug(title: str) -> str:
    s = re.sub(r"[^\w一-鿿\-]", "-", title.strip())
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s[:60] or "untitled"


def _unique_path(base: Path, slug: str) -> Path:
    p = base / f"{slug}.md"
    i = 2
    while p.exists():
        p = base / f"{slug}-{i}.md"
        i += 1
    return p


def _est_text_height(text: str, max_chars: int, line_h: int) -> int:
    """Estimate rendered text height in px."""
    lines: list[str] = []
    for para in str(text).split("\n"):
        if not para:
            lines.append("")
            continue
        s = para
        while len(s) > max_chars:
            lines.append(s[:max_chars])
            s = s[max_chars:]
        lines.append(s)
    return max(1, len(lines)) * line_h


def _resolve_images(items: list[dict], folder: str) -> list[dict]:
    """将 image 元素中的 HTTP URL 下载后交给 Rust 保存，返回替换后的 items 列表。"""
    _mime = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "gif": "image/gif",
        "webp": "image/webp",
        "svg": "image/svg+xml",
    }
    result: list[dict] = []
    for item in items:
        item = dict(item)
        if item.get("type") == "image":
            src = str(item.get("src", ""))
            if src.startswith("http"):
                try:
                    ext = src.split("?")[0].rsplit(".", 1)[-1][:5].lower() or "jpg"
                    if ext not in _mime:
                        ext = "jpg"
                    req = urllib.request.Request(
                        src, headers={"User-Agent": "Mozilla/5.0 (compatible; InkNote/1.0)"}
                    )
                    with urllib.request.urlopen(req, timeout=12) as resp:
                        image_bytes = resp.read()
                    saved = host_client.save_asset(
                        image_bytes,
                        _mime[ext],
                        original_name=f"img-{uuid.uuid4().hex[:8]}.{ext}",
                        folder=folder,
                    )
                    item["src"] = saved["absolute_path"]
                except Exception:
                    item["src"] = ""
        if item.get("type") == "columns":
            new_cols = []
            for col in item.get("columns", []):
                col = dict(col)
                col["items"] = _resolve_images(col.get("items", []), folder)
                new_cols.append(col)
            item["columns"] = new_cols
        result.append(item)
    return result


# ─── Layout Engine ────────────────────────────────────────────────────────────

class LayoutEngine:
    """语义元素 → AnnotationStroke 列表 + 画布高度。"""

    # h2 自动轮换配色：(文字色, 背景浅色)
    _H2_PALETTE: list[tuple[str, str]] = [
        ("#1a6b3a", "#e8f5e9"),   # 绿
        ("#d97706", "#fff3e0"),   # 橙
        ("#1a4fa0", "#e3f2fd"),   # 蓝
        ("#be185d", "#fce4ec"),   # 粉
        ("#0f766e", "#e0f2f1"),   # 青
        ("#7c3aed", "#ede9fe"),   # 紫
    ]

    def __init__(self, theme: str = "violet", font_scheme: str = "mixed") -> None:
        self.strokes: list[dict] = []
        self.y = 80                            # 当前垂直游标
        self.anchors: dict[str, dict] = {}    # id → {x,y,w,h,cx,cy}
        self._pending: list[dict] = []        # 待处理的 arrow 元素
        self._h2_count = 0                    # 用于自动轮换 h2 配色
        self.theme_name = theme if theme in _THEMES else "violet"
        self.theme = _THEMES[self.theme_name]
        self.font_scheme_name = font_scheme if font_scheme in _FONT_SCHEMES else "mixed"
        self.font_scheme = _FONT_SCHEMES[self.font_scheme_name]

    def _theme_color(self, index: int = 0) -> str:
        accents = self.theme["accents"]
        assert isinstance(accents, list)
        return str(accents[index % len(accents)])

    def _role_font(self, text: object, role: str = "body", explicit: str | None = None) -> str:
        """按排版角色选已打包字体；用户显式指定时不擅自覆盖。"""
        normalized = _normalize_font_family(explicit)
        return normalized or self.font_scheme.get(role, self.font_scheme["body"])

    # ── 公共接口 ──────────────────────────────────────────────────────────────

    def layout_all(self, items: list[dict]) -> tuple[list[dict], int]:
        for item in items:
            self._dispatch(item)
        self._draw_arrows()
        height = max(A4_H, self.y + 80)
        return self.strokes, height

    # ── 分发 ──────────────────────────────────────────────────────────────────

    def _dispatch(self, item: dict) -> None:
        t = item.get("type", "")
        if t == "h1":
            self._h1(item)
        elif t == "h2":
            self._h2(item)
        elif t in ("bullet", "p", "paragraph", "text_line"):
            self._bullet(item)
        elif t == "note":
            self._sticky(item)
        elif t in ("box", "frame"):
            self._box(item)
        elif t == "callout":
            self._callout(item)
        elif t == "divider":
            self._divider()
        elif t in ("arrow", "connect", "link"):
            self._pending.append(item)
        elif t == "columns":
            self._columns(item)
        elif t == "image":
            self._image(item)
        elif t == "highlight":
            self._highlight(item)
        elif t == "table":
            self._table(item)
        elif t in ("hero", "cover"):
            self._hero(item)
        elif t in ("card_grid", "grid_cards", "cards"):
            self._card_grid(item)
        elif t in ("process", "flow", "steps"):
            self._process(item)
        elif t in ("feature_panel", "split_panel", "asymmetric_panel"):
            self._feature_panel(item)
        elif t in ("panel", "layout", "container"):
            self._panel(item)
        elif t == "spacer":
            self.y += int(item.get("height", 20))

    # ── 工具方法 ──────────────────────────────────────────────────────────────

    def _add(self, stroke: dict) -> None:
        stroke.setdefault("id", _new_id())
        self.strokes.append(stroke)

    def _icon_at(self, icon: object, x: int, y: int, size: int, color: str) -> None:
        """插入主题色 Tabler SVG，而非 emoji 文本。"""
        self._add({
            "tool": "image", "color": color, "width": 1, "opacity": 1,
            "points": [{"x": x, "y": y, "t": 0}],
            "box": {"x": x, "y": y, "width": size, "height": size},
            "iconName": _EMOJI_ICON_ALIASES.get(str(icon).strip(), str(icon).strip()) or "circle-dot",
            "src": _tabler_icon_src(icon, color),
        })

    def _shape_style(self, item: dict, color: str, bg_default: str = "none") -> dict:
        bg_style = str(item.get("backgroundStyle", bg_default))
        border_style = str(item.get("borderStyle", item.get("lineStyle", "solid")))
        return {
            "backgroundStyle": bg_style,
            "backgroundColor": _resolve_color(item.get("backgroundColor"), "#ffffff"),
            "borderStyle": border_style,
            "borderColor": _resolve_color(item.get("borderColor"), color),
            "borderWidth": float(item.get("borderWidth", item.get("width", 2))),
        }

    def _anchor(self, elem_id: str | None, x: int, y: int, w: int, h: int) -> None:
        if elem_id:
            self.anchors[elem_id] = {
                "x": x, "y": y, "w": w, "h": h,
                "cx": x + w // 2, "cy": y + h // 2,
            }

    def _text_at(
        self, text: object, x: int, y: int, w: int, h: int, *, color: str = C["ink"],
        font_size: int = 18, font_family: str | None = None, role: str = "body",
    ) -> None:
        """写一个已经由复合布局计算好坐标的文字块。"""
        value = str(text)
        if not value:
            return
        self._add({
            "tool": "plaintext", "color": _resolve_color(color, C["ink"]),
            "width": 1, "opacity": 1.0,
            "points": [{"x": x, "y": y, "t": 0}],
            "box": {"x": x, "y": y, "width": w, "height": h},
            "text": value, "fontSize": font_size,
            "fontFamily": self._role_font(value, role, font_family),
        })

    # ── 元素渲染 ──────────────────────────────────────────────────────────────

    def _h1(self, item: dict) -> None:
        text = str(item.get("text", ""))
        x, y = MARGIN_L, self.y
        self._add({
            "tool": "plaintext", "color": C["ink"],
            "width": 2, "opacity": 1.0,
            "points": [{"x": x, "y": y, "t": 0}],
            "box": {"x": x, "y": y, "width": CONTENT_W, "height": 54},
            "text": text, "fontSize": 34, "fontFamily": self._role_font(text, "display", item.get("fontFamily")),
        })
        uy = y + 50
        self._add({
            "tool": "line", "color": C["ink"],
            "width": 2, "opacity": 0.5, "lineStyle": "solid",
            "points": [{"x": x, "y": uy, "t": 0}, {"x": x + CONTENT_W, "y": uy, "t": 1}],
        })
        self._anchor(item.get("id"), x, y, CONTENT_W, 54)
        self.y = y + 70

    def _hero(self, item: dict) -> None:
        """信息图式封面：标签、主标题、副标题和要点徽章在同一区域完成。"""
        title = str(item.get("title", item.get("text", "")))
        subtitle = str(item.get("subtitle", ""))
        kicker = str(item.get("kicker", item.get("eyebrow", "")))
        badges = [str(value) for value in item.get("badges", []) if str(value)]
        color = _resolve_color(item.get("color"), str(self.theme["primary"]))
        background = _resolve_color(item.get("backgroundColor"), str(self.theme["hero"]))
        y = self.y + 8
        h = max(148, int(item.get("height", 168)))
        x = MARGIN_L

        self._add({
            "tool": "rectangle", "color": color, "width": 1.5, "opacity": 0.82,
            "backgroundStyle": item.get("backgroundStyle", "solid"),
            "backgroundColor": background, "borderStyle": item.get("borderStyle", "solid"),
            "borderColor": _resolve_color(item.get("borderColor"), color), "borderWidth": 1.5,
            "points": [{"x": x, "y": y, "t": 0}, {"x": x + CONTENT_W, "y": y + h, "t": 1}],
        })
        text_w = CONTENT_W - 36
        cursor_y = y + 18
        if kicker:
            self._text_at(kicker, x + 18, cursor_y, text_w, 24, color=color, font_size=15,
                          font_family=item.get("fontFamily"), role="label")
            cursor_y += 24
        self._text_at(title, x + 18, cursor_y, text_w, 58, color=C["ink"], font_size=34,
                      font_family=item.get("fontFamily"), role="display")
        cursor_y += 58
        if subtitle:
            self._text_at(subtitle, x + 18, cursor_y, text_w, 30, color=color, font_size=18,
                          font_family=item.get("fontFamily"), role="body")
            cursor_y += 34
        if badges:
            badge_x = x + 18
            for badge in badges[:5]:
                badge_w = min(150, max(78, 24 + len(badge) * 13))
                if badge_x + badge_w > x + CONTENT_W - 18:
                    break
                self._add({
                    "tool": "rectangle", "color": color, "width": 1, "opacity": 0.7,
                    "backgroundStyle": "solid", "backgroundColor": "#ffffff",
                    "borderStyle": "solid", "borderColor": color, "borderWidth": 1,
                    "points": [{"x": badge_x, "y": y + h - 34, "t": 0},
                               {"x": badge_x + badge_w, "y": y + h - 12, "t": 1}],
                })
                self._text_at(badge, badge_x + 5, y + h - 32, badge_w - 10, 18,
                              color=color, font_size=13, font_family=item.get("fontFamily"), role="label")
                badge_x += badge_w + 8
        self._anchor(item.get("id"), x, y, CONTENT_W, h)
        self.y = y + h + 16

    def _card_grid(self, item: dict) -> None:
        """对齐的知识卡片网格，代替多个顺序 box 的长纵列。"""
        cards = [card for card in item.get("cards", item.get("items", [])) if isinstance(card, dict)]
        if not cards:
            return
        cols = max(1, min(4, int(item.get("columns", item.get("cols", 2)))))
        cols = min(cols, len(cards))
        gap = int(item.get("gap", 14))
        card_w = (CONTENT_W - gap * (cols - 1)) // cols
        pad = 12
        y = self.y + 8
        title = str(item.get("title", ""))
        if title:
            self._text_at(title, MARGIN_L, y, CONTENT_W, 30,
                          color=_resolve_color(item.get("color"), C["accent"]), font_size=22,
                          font_family=item.get("fontFamily"), role="section")
            y += 38

        for start in range(0, len(cards), cols):
            row = cards[start:start + cols]
            heights: list[int] = []
            for card in row:
                card_title = str(card.get("title", ""))
                body = str(card.get("text", card.get("description", "")))
                icon_h = 22 if card.get("icon", card.get("label")) else 0
                title_h = max(28, _est_text_height(card_title, max(8, int((card_w - pad * 2) / 11)), 23) + 4) if card_title else 0
                body_h = _est_text_height(body, max(8, int((card_w - pad * 2) / 9)), 21) + 4 if body else 0
                # icon + 标题 + 正文都必须计算入卡高；之前遗漏 icon，正文只剩约 20px 而被裁切。
                heights.append(max(116, pad * 2 + icon_h + title_h + body_h))
            row_h = max(heights)
            for index, card in enumerate(row):
                x = MARGIN_L + index * (card_w + gap)
                color = _resolve_color(card.get("color"), self._theme_color(start + index))
                bg = _resolve_color(card.get("backgroundColor"), str(self.theme["surface"]))
                self._add({
                    "tool": "rectangle", "color": color, "width": 1.5, "opacity": 0.75,
                    "backgroundStyle": card.get("backgroundStyle", "solid"), "backgroundColor": bg,
                    "borderStyle": card.get("borderStyle", "solid"), "borderColor": _resolve_color(card.get("borderColor"), color),
                    "borderWidth": float(card.get("borderWidth", 1.5)),
                    "points": [{"x": x, "y": y, "t": 0}, {"x": x + card_w, "y": y + row_h, "t": 1}],
                })
                cursor_y = y + pad
                icon = str(card.get("icon", card.get("label", "")))
                if icon:
                    self._icon_at(icon, x + pad, cursor_y, 20, color)
                    cursor_y += 24
                card_title = str(card.get("title", ""))
                if card_title:
                    title_h = max(28, _est_text_height(card_title, max(8, int((card_w - pad * 2) / 11)), 23) + 4)
                    self._text_at(card_title, x + pad, cursor_y, card_w - pad * 2, title_h, color=C["ink"],
                                  font_size=19, font_family=card.get("fontFamily", item.get("fontFamily")), role="section")
                    cursor_y += title_h
                body = str(card.get("text", card.get("description", "")))
                self._text_at(body, x + pad, cursor_y, card_w - pad * 2, y + row_h - cursor_y - pad,
                              color=C["ink"], font_size=15, font_family=card.get("fontFamily", item.get("fontFamily")), role="body")
                self._anchor(card.get("id"), x, y, card_w, row_h)
            y += row_h + gap
        self._anchor(item.get("id"), MARGIN_L, self.y + 8, CONTENT_W, y - (self.y + 8) - gap)
        self.y = y + 4

    def _process(self, item: dict) -> None:
        """横向步骤流：将 3–5 个过程节点并列，并由箭头表达关系。"""
        steps = [step for step in item.get("steps", item.get("items", [])) if isinstance(step, dict)]
        if not steps:
            return
        max_per_row = max(2, min(5, int(item.get("columns", 5))))
        gap = 30
        y = self.y + 8
        title = str(item.get("title", ""))
        if title:
            self._text_at(title, MARGIN_L, y, CONTENT_W, 30,
                          color=_resolve_color(item.get("color"), C["accent"]), font_size=22,
                          font_family=item.get("fontFamily"), role="section")
            y += 38
        for start in range(0, len(steps), max_per_row):
            row = steps[start:start + max_per_row]
            step_w = (CONTENT_W - gap * (len(row) - 1)) // len(row)
            row_h = max(94, int(item.get("stepHeight", 110)))
            anchors: list[dict] = []
            for index, step in enumerate(row):
                x = MARGIN_L + index * (step_w + gap)
                color = _resolve_color(step.get("color"), self._theme_color(start + index))
                self._add({
                    "tool": "rectangle", "color": color, "width": 1.5, "opacity": 0.75,
                    "backgroundStyle": step.get("backgroundStyle", "solid"),
                    "backgroundColor": _resolve_color(step.get("backgroundColor"), str(self.theme["surface"])),
                    "borderStyle": step.get("borderStyle", "solid"), "borderColor": color, "borderWidth": 1.5,
                    "points": [{"x": x, "y": y, "t": 0}, {"x": x + step_w, "y": y + row_h, "t": 1}],
                })
                number = str(step.get("number", start + index + 1)).zfill(2)
                self._text_at(number, x + 10, y + 9, step_w - 20, 20, color=color, font_size=16,
                              font_family=step.get("fontFamily", item.get("fontFamily")), role="label")
                self._text_at(step.get("title", ""), x + 10, y + 31, step_w - 20, 26, color=C["ink"], font_size=18,
                              font_family=step.get("fontFamily", item.get("fontFamily")), role="section")
                self._text_at(step.get("text", step.get("description", "")), x + 10, y + 58, step_w - 20, row_h - 68,
                              color=C["ink"], font_size=14, font_family=step.get("fontFamily", item.get("fontFamily")), role="body")
                anchors.append({"x": x, "y": y, "w": step_w, "h": row_h, "color": color})
                self._anchor(step.get("id"), x, y, step_w, row_h)
            for left, right in zip(anchors, anchors[1:]):
                cy = left["y"] + left["h"] // 2
                self._add({
                    "tool": "arrow", "color": _resolve_color(item.get("arrowColor"), str(self.theme["primary"])), "width": 2, "opacity": 0.75,
                    "lineStyle": "solid",
                    "points": [{"x": left["x"] + left["w"] + 3, "y": cy, "t": 0},
                               {"x": right["x"] - 3, "y": cy, "t": 1}],
                })
            y += row_h + 24
        self._anchor(item.get("id"), MARGIN_L, self.y + 8, CONTENT_W, y - (self.y + 8) - 24)
        self.y = y

    def _feature_panel(self, item: dict) -> None:
        """不对称嵌套区块：顶部标题 + 左侧卡片栈 + 右侧贯穿媒体面板。"""
        x, y = MARGIN_L, self.y + 10
        gap, pad, header_h = 16, 14, 62
        left = item.get("left", {}) if isinstance(item.get("left"), dict) else {}
        right = item.get("right", {}) if isinstance(item.get("right"), dict) else {}
        cards = [card for card in left.get("items", []) if isinstance(card, dict)]
        cards = cards[:5]
        color = _resolve_color(item.get("color"), str(self.theme["primary"]))
        surface = _resolve_color(item.get("backgroundColor"), str(self.theme["surface"]))
        panel_w = CONTENT_W
        left_w = int(item.get("leftWidth", panel_w * 0.54))
        left_w = max(260, min(panel_w - 210, left_w))
        right_w = panel_w - left_w - gap - pad * 2
        content_x, content_y = x + pad, y + header_h + 8
        left_x, right_x = content_x, content_x + left_w + gap

        card_heights: list[int] = []
        for card in cards:
            title = str(card.get("title", ""))
            text = str(card.get("text", card.get("description", "")))
            title_h = max(21, _est_text_height(title, max(8, int((left_w - 74) / 10)), 20) + 3)
            text_h = _est_text_height(text, max(8, int((left_w - 74) / 8)), 18) + 3 if text else 0
            card_heights.append(max(64, 16 + title_h + text_h + 12))
        left_h = sum(card_heights) + gap * max(0, len(cards) - 1)
        media_h = max(int(right.get("height", 260)), left_h)
        h = header_h + 8 + media_h + pad

        # 最外层先绘制，确保其余元素都处在同一张“版面”上。
        self._add({
            "tool": "rectangle", "color": color, "width": 1.5, "opacity": 0.86,
            "backgroundStyle": "solid", "backgroundColor": surface,
            "borderStyle": "solid", "borderColor": color, "borderWidth": 1.5,
            "points": [{"x": x, "y": y, "t": 0}, {"x": x + panel_w, "y": y + h, "t": 1}],
        })
        number = str(item.get("number", item.get("index", ""))).zfill(2)
        if number and number != "00":
            self._add({
                "tool": "rectangle", "color": color, "width": 0, "opacity": 1,
                "backgroundStyle": "solid", "backgroundColor": color, "borderStyle": "none",
                "points": [{"x": x + 10, "y": y + 10, "t": 0}, {"x": x + 70, "y": y + 48, "t": 1}],
            })
            self._text_at(number, x + 15, y + 13, 50, 30, color="#ffffff", font_size=22,
                          font_family=item.get("fontFamily"), role="label")
        title_x = x + (82 if number and number != "00" else 18)
        self._text_at(item.get("title", ""), title_x, y + 13, x + panel_w - title_x - 18, 30,
                      color=str(self.theme["ink"]), font_size=25, font_family=item.get("fontFamily"), role="display")
        subtitle = str(item.get("subtitle", ""))
        if subtitle:
            self._text_at(subtitle, title_x, y + 40, x + panel_w - title_x - 18, 18,
                          color=color, font_size=14, font_family=item.get("fontFamily"), role="body")

        cy = content_y
        for index, card in enumerate(cards):
            card_h = card_heights[index]
            card_color = _resolve_color(card.get("color"), self._theme_color(index))
            self._add({
                "tool": "rectangle", "color": card_color, "width": 1, "opacity": 0.72,
                "backgroundStyle": "solid", "backgroundColor": "#ffffff",
                "borderStyle": "solid", "borderColor": card_color, "borderWidth": 1,
                "points": [{"x": left_x, "y": cy, "t": 0}, {"x": left_x + left_w, "y": cy + card_h, "t": 1}],
            })
            icon = str(card.get("icon", "circle-dot"))
            self._icon_at(icon, left_x + 12, cy + 17, 26, card_color)
            text_x, text_w = left_x + 54, left_w - 66
            title = str(card.get("title", ""))
            self._text_at(title, text_x, cy + 10, text_w, 25, color=str(self.theme["ink"]), font_size=18,
                          font_family=card.get("fontFamily", item.get("fontFamily")), role="section")
            body = str(card.get("text", card.get("description", "")))
            if body:
                self._text_at(body, text_x, cy + 33, text_w, card_h - 39, color=str(self.theme["ink"]), font_size=14,
                              font_family=card.get("fontFamily", item.get("fontFamily")), role="body")
            self._anchor(card.get("id"), left_x, cy, left_w, card_h)
            cy += card_h + gap

        # 右栏始终是一整块媒体/图谱面板；无图片时也保留有设计感的深色占位，不退化成空白。
        media_bg = _resolve_color(right.get("backgroundColor"), "#2b2540")
        self._add({
            "tool": "rectangle", "color": color, "width": 1.5, "opacity": 0.95,
            "backgroundStyle": "solid", "backgroundColor": media_bg,
            "borderStyle": "solid", "borderColor": color, "borderWidth": 1.5,
            "points": [{"x": right_x, "y": content_y, "t": 0}, {"x": right_x + right_w, "y": content_y + media_h, "t": 1}],
        })
        src = str(right.get("src", right.get("image", "")))
        media_title = str(right.get("title", right.get("caption", "")))
        title_h = 28 if media_title else 0
        if src:
            self._add({
                "tool": "image", "color": color, "width": 1, "opacity": 1,
                "points": [{"x": right_x + 8, "y": content_y + 8, "t": 0},
                           {"x": right_x + right_w - 8, "y": content_y + media_h - title_h - 12, "t": 1}],
                "box": {"x": right_x + 8, "y": content_y + 8, "width": right_w - 16,
                        "height": media_h - title_h - 20}, "src": src,
            })
        else:
            self._text_at(right.get("placeholder", "知识图谱 / 核心视觉"), right_x + 14, content_y + media_h // 2 - 18,
                          right_w - 28, 36, color="#e7ddff", font_size=16, font_family=item.get("fontFamily"), role="section")
        if media_title:
            self._text_at(media_title, right_x + 10, content_y + media_h - title_h - 5, right_w - 20, title_h,
                          color="#ffffff", font_size=14, font_family=right.get("fontFamily", item.get("fontFamily")), role="label")
        self._anchor(right.get("id"), right_x, content_y, right_w, media_h)
        self._anchor(item.get("id"), x, y, panel_w, h)
        self.y = y + h + 18

    # ── 通用嵌套面板 ──────────────────────────────────────────────────────────

    def _measure_panel_node(self, node: dict, width: int) -> int:
        """根据可用宽度测量递归节点。此处只处理语义尺寸，永不要求 Agent 提供坐标。"""
        kind = str(node.get("type", "card"))
        if kind in ("media", "image_panel"):
            return max(150, int(node.get("minHeight", node.get("height", 210))))
        if kind in ("text", "label"):
            fs = _SIZE_MAP.get(str(node.get("size", "")), 18)
            return max(fs + 12, _est_text_height(str(node.get("text", "")), max(8, int(width / (fs * 0.55))), fs + 6) + 10)
        if kind in ("card", "info_card"):
            title = str(node.get("title", ""))
            body = str(node.get("text", node.get("description", "")))
            icon_h = 22 if node.get("icon") else 0
            title_h = max(25, _est_text_height(title, max(8, int((width - 44) / 10)), 21) + 4) if title else 0
            body_h = _est_text_height(body, max(8, int((width - 44) / 8)), 18) + 4 if body else 0
            return max(64, 22 + icon_h + title_h + body_h)

        # panel/container：先加自身内边距和可选标题，再递归测子节点。
        padding = int(node.get("padding", 14))
        gap = int(node.get("gap", 12))
        title_h = 34 if node.get("title") else 0
        children = [child for child in node.get("children", []) if isinstance(child, dict)]
        if not children:
            return max(int(node.get("minHeight", 80)), padding * 2 + title_h)
        inner_w = max(80, width - padding * 2)
        direction = str(node.get("layout", node.get("direction", "column")))
        if direction == "row":
            ratios = node.get("ratios", [])
            total = sum(float(value) for value in ratios[:len(children)] if isinstance(value, (int, float))) or len(children)
            child_heights = []
            for index, child in enumerate(children):
                ratio = float(ratios[index]) if index < len(ratios) and isinstance(ratios[index], (int, float)) else 1
                child_w = max(80, int((inner_w - gap * (len(children) - 1)) * ratio / total))
                child_heights.append(self._measure_panel_node(child, child_w))
            content_h = max(child_heights)
        elif direction == "grid":
            cols = max(1, min(4, int(node.get("columns", 2))))
            cell_w = max(80, int((inner_w - gap * (cols - 1)) / cols))
            rows = [children[index:index + cols] for index in range(0, len(children), cols)]
            content_h = sum(max(self._measure_panel_node(child, cell_w) for child in row) for row in rows) + gap * (len(rows) - 1)
        else:
            content_h = sum(self._measure_panel_node(child, inner_w) for child in children) + gap * (len(children) - 1)
        return max(int(node.get("minHeight", 0)), padding * 2 + title_h + content_h)

    def _draw_panel_node(self, node: dict, x: int, y: int, width: int, height: int) -> None:
        kind = str(node.get("type", "card"))
        color = _resolve_color(node.get("color"), str(self.theme["primary"]))
        if kind in ("media", "image_panel"):
            bg = _resolve_color(node.get("backgroundColor"), "#2b2540")
            self._add({"tool": "rectangle", "color": color, "width": 1.5, "opacity": 0.96,
                       "backgroundStyle": "solid", "backgroundColor": bg, "borderStyle": "solid",
                       "borderColor": color, "borderWidth": 1.5,
                       "points": [{"x": x, "y": y, "t": 0}, {"x": x + width, "y": y + height, "t": 1}]})
            title = str(node.get("title", node.get("caption", "")))
            src = str(node.get("src", node.get("image", "")))
            title_h = 28 if title else 0
            if src:
                self._add({"tool": "image", "color": color, "width": 1, "opacity": 1,
                           "points": [{"x": x + 8, "y": y + 8, "t": 0}, {"x": x + width - 8, "y": y + height - title_h - 10, "t": 1}],
                           "box": {"x": x + 8, "y": y + 8, "width": width - 16, "height": height - title_h - 18}, "src": src})
            else:
                self._text_at(node.get("placeholder", "视觉内容"), x + 12, y + height // 2 - 18, width - 24, 36,
                              color="#e7ddff", font_size=16, font_family=node.get("fontFamily"), role="section")
            if title:
                self._text_at(title, x + 10, y + height - title_h - 4, width - 20, title_h, color="#ffffff",
                              font_size=14, font_family=node.get("fontFamily"), role="label")
            self._anchor(node.get("id"), x, y, width, height)
            return
        if kind in ("text", "label"):
            self._text_at(node.get("text", ""), x, y, width, height, color=color,
                          font_size=_SIZE_MAP.get(str(node.get("size", "")), 18), font_family=node.get("fontFamily"), role="body")
            self._anchor(node.get("id"), x, y, width, height)
            return
        if kind in ("card", "info_card"):
            self._add({"tool": "rectangle", "color": color, "width": 1, "opacity": 0.72,
                       "backgroundStyle": "solid", "backgroundColor": _resolve_color(node.get("backgroundColor"), "#ffffff"),
                       "borderStyle": "solid", "borderColor": color, "borderWidth": 1,
                       "points": [{"x": x, "y": y, "t": 0}, {"x": x + width, "y": y + height, "t": 1}]})
            cursor_x, cursor_y = x + 12, y + 11
            icon = str(node.get("icon", ""))
            if icon:
                self._icon_at(icon, cursor_x, cursor_y, 24, color)
                cursor_x += 38
            title = str(node.get("title", ""))
            if title:
                self._text_at(title, cursor_x, cursor_y, x + width - cursor_x - 10, 25, color=str(self.theme["ink"]),
                              font_size=17, font_family=node.get("fontFamily"), role="section")
                cursor_y += 24
            body = str(node.get("text", node.get("description", "")))
            if body:
                self._text_at(body, cursor_x, cursor_y, x + width - cursor_x - 10, y + height - cursor_y - 9,
                              color=str(self.theme["ink"]), font_size=14, font_family=node.get("fontFamily"), role="body")
            self._anchor(node.get("id"), x, y, width, height)
            return

        # panel/container 本体：可递归分为 column / row / grid。
        padding, gap = int(node.get("padding", 14)), int(node.get("gap", 12))
        self._add({"tool": "rectangle", "color": color, "width": float(node.get("borderWidth", 1.25)), "opacity": 0.78,
                   "backgroundStyle": node.get("backgroundStyle", "solid"),
                   "backgroundColor": _resolve_color(node.get("backgroundColor"), str(self.theme["surface"])),
                   "borderStyle": node.get("borderStyle", "solid"), "borderColor": _resolve_color(node.get("borderColor"), color),
                   "borderWidth": float(node.get("borderWidth", 1.25)),
                   "points": [{"x": x, "y": y, "t": 0}, {"x": x + width, "y": y + height, "t": 1}]})
        cursor_y = y + padding
        if node.get("title"):
            self._text_at(node["title"], x + padding, cursor_y, width - padding * 2, 26, color=color,
                          font_size=20, font_family=node.get("fontFamily"), role="section")
            cursor_y += 34
        children = [child for child in node.get("children", []) if isinstance(child, dict)]
        inner_x, inner_w = x + padding, width - padding * 2
        direction = str(node.get("layout", node.get("direction", "column")))
        if direction == "row" and children:
            ratios = node.get("ratios", [])
            total = sum(float(value) for value in ratios[:len(children)] if isinstance(value, (int, float))) or len(children)
            cx = inner_x
            for index, child in enumerate(children):
                ratio = float(ratios[index]) if index < len(ratios) and isinstance(ratios[index], (int, float)) else 1
                child_w = max(80, int((inner_w - gap * (len(children) - 1)) * ratio / total))
                self._draw_panel_node(child, cx, cursor_y, child_w, height - (cursor_y - y) - padding)
                cx += child_w + gap
        elif direction == "grid" and children:
            cols = max(1, min(4, int(node.get("columns", 2))))
            cell_w = max(80, int((inner_w - gap * (cols - 1)) / cols))
            cy = cursor_y
            for start in range(0, len(children), cols):
                row = children[start:start + cols]
                row_h = max(self._measure_panel_node(child, cell_w) for child in row)
                for index, child in enumerate(row):
                    self._draw_panel_node(child, inner_x + index * (cell_w + gap), cy, cell_w, row_h)
                cy += row_h + gap
        else:
            cy = cursor_y
            for child in children:
                child_h = self._measure_panel_node(child, inner_w)
                self._draw_panel_node(child, inner_x, cy, inner_w, child_h)
                cy += child_h + gap
        self._anchor(node.get("id"), x, y, width, height)

    def _panel(self, item: dict) -> None:
        """顶层递归面板入口。Agent 只声明层级和比例，布局引擎负责坐标。"""
        x, y, width = MARGIN_L, self.y + 10, CONTENT_W
        height = self._measure_panel_node(item, width)
        self._draw_panel_node(item, x, y, width, height)
        self.y = y + height + 18

    def _h2(self, item: dict) -> None:
        text = str(item.get("text", ""))
        fs = _SIZE_MAP.get(str(item.get("size", "")), 22)
        pad_v = 8
        bar_h = fs + pad_v * 2

        # 显式指定颜色 → 用指定色，否则自动轮换
        explicit_color = item.get("color")
        if explicit_color:
            color = _resolve_color(explicit_color, C["accent"])
            bg = None
        else:
            color = self._theme_color(self._h2_count)
            bg = str(self.theme["section"])
        self._h2_count += 1

        x, y = MARGIN_L, self.y + 10

        # 自动背景条（轮换模式），宽度留出左侧 4px 彩色竖线
        if bg:
            self._add({
                "tool": "rectangle", "color": bg,
                "width": 0, "opacity": 0.85,
                "backgroundStyle": "solid",
                "backgroundColor": bg,
                "borderStyle": "none",
                "points": [{"x": x + 6, "y": y, "t": 0},
                            {"x": x + CONTENT_W, "y": y + bar_h, "t": 1}],
            })
            # 左侧竖线
            self._add({
                "tool": "line", "color": color,
                "width": 4, "opacity": 0.9, "lineStyle": "solid",
                "points": [{"x": x + 2, "y": y, "t": 0},
                            {"x": x + 2, "y": y + bar_h, "t": 1}],
            })

        self._add({
            "tool": "plaintext", "color": color,
            "width": 1, "opacity": 1.0,
            "points": [{"x": x + (14 if bg else 0), "y": y + pad_v, "t": 0}],
            "box": {"x": x + (14 if bg else 0), "y": y + pad_v,
                    "width": CONTENT_W - (14 if bg else 0), "height": fs + 4},
            "text": text, "fontSize": fs, "fontFamily": self._role_font(text, "section", item.get("fontFamily")),
        })

        if not bg:
            # 无背景时保留下划线
            est_w = min(len(text) * (fs // 2), CONTENT_W)
            self._add({
                "tool": "line", "color": color,
                "width": 1.5, "opacity": 0.45, "lineStyle": "solid",
                "points": [{"x": x, "y": y + bar_h, "t": 0},
                            {"x": x + est_w, "y": y + bar_h, "t": 1}],
            })

        self._anchor(item.get("id"), x, y, CONTENT_W, bar_h)
        self.y = y + bar_h + 12

    def _bullet(self, item: dict) -> None:
        text = str(item.get("text", ""))
        indent = int(item.get("indent", 0))
        prefix = "• " if item.get("type") == "bullet" else ""
        color = _resolve_color(item.get("color"), C["ink"])
        fs = _SIZE_MAP.get(str(item.get("size", "")), 20)
        x = MARGIN_L + indent * 20
        cw = CONTENT_W - indent * 20
        line_h = fs + 6
        max_chars = max(12, int(cw / (fs * 0.55)))
        h = max(fs + 12, _est_text_height(prefix + text, max_chars, line_h) + 6)
        self._add({
            "tool": "plaintext", "color": color,
            "width": 1, "opacity": 1.0,
            "points": [{"x": x, "y": self.y, "t": 0}],
            "box": {"x": x, "y": self.y, "width": cw, "height": h},
            "text": prefix + text, "fontSize": fs, "fontFamily": self._role_font(prefix + text, "body", item.get("fontFamily")),
        })
        self._anchor(item.get("id"), x, self.y, cw, h)
        self.y += h + 6

    def _sticky(self, item: dict) -> None:
        text = str(item.get("text", ""))
        side = item.get("side", "left")
        w = int(item.get("width", 190))
        h = int(item.get("height", 114))
        if side == "right":
            x = CANVAS_W - MARGIN_R - w
        elif side == "center":
            x = (CANVAS_W - w) // 2
        else:
            x = MARGIN_L
        y = self.y + 6
        self._add({
            "tool": "text", "color": C["ink"],
            "width": 1, "opacity": 0.95,
            "points": [{"x": x, "y": y, "t": 0}],
            "box": {"x": x, "y": y, "width": w, "height": h},
            "text": text,
            "fontSize": int(item.get("fontSize", item.get("font_size", 16))),
            "fontFamily": _font_for_text(text, item.get("fontFamily")),
            "backgroundStyle": item.get("backgroundStyle", "solid"),
            "backgroundColor": _resolve_color(item.get("backgroundColor"), "#ffe77a"),
            "borderStyle": item.get("borderStyle", "solid"),
            "borderColor": _resolve_color(item.get("borderColor"), "#d8b23d"),
            "borderWidth": float(item.get("borderWidth", 1)),
        })
        self._anchor(item.get("id"), x, y, w, h)
        self.y = y + h + 12

    def _box(self, item: dict) -> None:
        text = str(item.get("text", ""))
        color = item.get("color", C["ink"])
        line_style = item.get("lineStyle", "solid")
        align = item.get("align", "left")
        pad = 16
        w = int(item.get("width", CONTENT_W))
        max_chars = max(12, (w - pad * 2) // 12)
        h = max(52, _est_text_height(text, max_chars, 26) + pad * 2)
        x = MARGIN_L
        if align == "center":
            x = (CANVAS_W - w) // 2
        elif align == "right":
            x = CANVAS_W - MARGIN_R - w
        y = self.y + 8
        self._add({
            "tool": "rectangle", "color": color,
            "width": 2, "opacity": 0.8, "lineStyle": line_style,
            **self._shape_style(item, color),
            "points": [{"x": x, "y": y, "t": 0}, {"x": x + w, "y": y + h, "t": 1}],
        })
        self._add({
            "tool": "plaintext", "color": color,
            "width": 1, "opacity": 1.0,
            "points": [{"x": x + pad, "y": y + pad, "t": 0}],
            "box": {"x": x + pad, "y": y + pad, "width": w - pad * 2, "height": h - pad * 2},
            "text": text, "fontSize": 20, "fontFamily": _font_for_text(text, item.get("fontFamily")),
        })
        self._anchor(item.get("id"), x, y, w, h)
        self.y = y + h + 16

    def _callout(self, item: dict) -> None:
        text = str(item.get("text", ""))
        color = item.get("color", C["blue"])
        align = item.get("align", "left")
        pad = 20
        w = int(item.get("width", min(CONTENT_W, 440)))
        max_chars = max(12, (w - pad * 2) // 12)
        h = max(60, _est_text_height(text, max_chars, 26) + pad * 2)
        x = MARGIN_L
        if align == "center":
            x = (CANVAS_W - w) // 2
        y = self.y + 8
        self._add({
            "tool": "ellipse", "color": color,
            "width": 2, "opacity": 0.65,
            **self._shape_style(item, color),
            "points": [{"x": x, "y": y, "t": 0}, {"x": x + w, "y": y + h, "t": 1}],
        })
        self._add({
            "tool": "plaintext", "color": color,
            "width": 1, "opacity": 1.0,
            "points": [{"x": x + pad, "y": y + pad, "t": 0}],
            "box": {"x": x + pad, "y": y + pad, "width": w - pad * 2, "height": h - pad * 2},
            "text": text, "fontSize": 20, "fontFamily": _font_for_text(text, item.get("fontFamily")),
        })
        self._anchor(item.get("id"), x, y, w, h)
        self.y = y + h + 16

    def _divider(self) -> None:
        y = self.y + 14
        x1, x2 = MARGIN_L + 20, CANVAS_W - MARGIN_R - 20
        self._add({
            "tool": "line", "color": C["lgray"],
            "width": 1, "opacity": 0.45, "lineStyle": "dashed",
            "points": [{"x": x1, "y": y, "t": 0}, {"x": x2, "y": y, "t": 1}],
        })
        self.y = y + 20

    def _image(self, item: dict) -> None:
        src = str(item.get("src", ""))
        caption = str(item.get("caption", ""))
        align = item.get("align", "left")
        w = min(int(item.get("width", 300)), CONTENT_W)
        h = int(item.get("height", int(w * 2 / 3)))   # 默认 3:2 比例
        if align == "center":
            x = (CANVAS_W - w) // 2
        elif align == "right":
            x = CANVAS_W - MARGIN_R - w
        else:
            x = MARGIN_L
        y = self.y + 8
        if src:
            self._add({
                "tool": "image", "color": C["ink"],
                "width": 1, "opacity": 1.0,
                "points": [{"x": x, "y": y, "t": 0}, {"x": x + w, "y": y + h, "t": 1}],
                "box": {"x": x, "y": y, "width": w, "height": h},
                "src": src,
            })
        else:
            # 无 src 时画占位矩形
            self._add({
                "tool": "rectangle", "color": C["lgray"],
                "width": 1, "opacity": 0.4, "lineStyle": "dashed",
                "points": [{"x": x, "y": y, "t": 0}, {"x": x + w, "y": y + h, "t": 1}],
            })
            self._add({
                "tool": "plaintext", "color": C["lgray"],
                "width": 1, "opacity": 0.7,
                "points": [{"x": x + 10, "y": y + h // 2 - 10, "t": 0}],
                "box": {"x": x + 10, "y": y + h // 2 - 10, "width": w - 20, "height": 30},
                "text": f"📷 {caption}" if caption else "📷 图片",
                "fontSize": 18, "fontFamily": _font_for_text(caption),
            })
        cap_y = y + h + 6
        if caption and src:
            self._add({
                "tool": "plaintext", "color": C["gray"],
                "width": 1, "opacity": 0.7,
                "points": [{"x": x, "y": cap_y, "t": 0}],
                "box": {"x": x, "y": cap_y, "width": w, "height": 24},
                "text": caption, "fontSize": 14, "fontFamily": _font_for_text(caption),
            })
            self.y = cap_y + 28
        else:
            self.y = cap_y + 10
        self._anchor(item.get("id"), x, y, w, h)

    def _highlight(self, item: dict) -> None:
        text = str(item.get("text", ""))
        color_name = str(item.get("color", "yellow"))
        bg, fg = _HIGHLIGHT_COLORS.get(color_name, _HIGHLIGHT_COLORS["yellow"])
        fs = _SIZE_MAP.get(str(item.get("size", "")), 20)
        lh = fs + 6
        pad_x, pad_y = 12, 8
        max_chars = max(12, int((CONTENT_W - pad_x * 2) / (fs * 0.55)))
        h = max(fs + pad_y * 2, _est_text_height(text, max_chars, lh) + pad_y * 2)
        x, y = MARGIN_L, self.y + 6
        # 填色背景（借用 rectangle 的 fill 扩展属性，SVG 渲染器检查 fill 字段）
        self._add({
            "tool": "rectangle", "color": bg,
            "width": 0, "opacity": 0.85, "lineStyle": "solid",
            "backgroundStyle": "solid",
            "backgroundColor": bg,
            "borderStyle": "none",
            "points": [{"x": x, "y": y, "t": 0}, {"x": x + CONTENT_W, "y": y + h, "t": 1}],
        })
        self._add({
            "tool": "plaintext", "color": fg,
            "width": 1, "opacity": 1.0,
            "points": [{"x": x + pad_x, "y": y + pad_y, "t": 0}],
            "box": {"x": x + pad_x, "y": y + pad_y,
                    "width": CONTENT_W - pad_x * 2, "height": h - pad_y * 2},
            "text": text, "fontSize": fs, "fontFamily": _font_for_text(text, item.get("fontFamily")),
        })
        self._anchor(item.get("id"), x, y, CONTENT_W, h)
        self.y = y + h + 10

    def _columns(self, item: dict) -> None:
        cols: list[dict] = item.get("columns", [])
        if not cols:
            return
        n = len(cols)
        card = bool(item.get("card", False))
        gap = 16 if card else 20
        card_pad = 12
        col_w = (CONTENT_W - gap * (n - 1)) // n
        inner_w = col_w - card_pad * 2 if card else col_w
        start_y = self.y + (8 if card else 0)
        max_y = start_y
        col_end_ys: list[int] = []

        for i, col in enumerate(cols):
            cx = MARGIN_L + i * (col_w + gap)
            inner_x = cx + card_pad if card else cx
            cy = start_y + (card_pad if card else 0)

            # 列标题（card 模式下 col.title 作为列头）
            col_title = col.get("title", "")
            if col_title:
                fs = 20
                lh = fs + 4
                th = max(lh + 4, _est_text_height(col_title, inner_w // 12, lh) + 6)
                color = col.get("color", C["accent"])
                self._add({
                    "tool": "plaintext", "color": color,
                    "width": 1, "opacity": 1.0,
                    "points": [{"x": inner_x, "y": cy, "t": 0}],
                    "box": {"x": inner_x, "y": cy, "width": inner_w, "height": th},
                    "text": col_title, "fontSize": fs, "fontFamily": _font_for_text(col_title, col.get("fontFamily")),
                })
                # 标题下划线
                self._add({
                    "tool": "line", "color": color,
                    "width": 1, "opacity": 0.4, "lineStyle": "solid",
                    "points": [{"x": inner_x, "y": cy + th - 4, "t": 0},
                               {"x": inner_x + inner_w, "y": cy + th - 4, "t": 1}],
                })
                cy += th + 4

            for sub in col.get("items", []):
                t = sub.get("type", "")
                text = str(sub.get("text", ""))
                if t in ("h1", "h2", "h3"):
                    fs = 20 if t == "h2" else (24 if t == "h1" else 17)
                    lh = fs + 5
                    h = max(lh + 4, _est_text_height(text, inner_w // 12, lh) + 6)
                    self._add({
                        "tool": "plaintext", "color": C["accent"],
                        "width": 1, "opacity": 1.0,
                        "points": [{"x": inner_x, "y": cy, "t": 0}],
                        "box": {"x": inner_x, "y": cy, "width": inner_w, "height": h},
                        "text": text, "fontSize": fs, "fontFamily": _font_for_text(text, sub.get("fontFamily")),
                    })
                    cy += h + 4
                elif t in ("box", "frame"):
                    bcolor = sub.get("color", C["blue"])
                    bpad = 8
                    bw = inner_w
                    # 用与 SVG 渲染一致的 max_chars 估算行数，避免截断
                    _fs = 16
                    _lh = _fs + 6
                    _mc = max(8, int((bw - bpad * 2) / (_fs * 0.55)))
                    bh = max(40, _est_text_height(text, _mc, _lh) + bpad * 2 + 4)
                    self._add({
                        "tool": "rectangle", "color": bcolor,
                        "width": 1.5, "opacity": 0.7, "lineStyle": "solid",
                        **self._shape_style(sub, bcolor),
                        "points": [{"x": inner_x, "y": cy, "t": 0},
                                   {"x": inner_x + bw, "y": cy + bh, "t": 1}],
                    })
                    self._add({
                        "tool": "plaintext", "color": bcolor,
                        "width": 1, "opacity": 1.0,
                        "points": [{"x": inner_x + bpad, "y": cy + bpad, "t": 0}],
                        "box": {"x": inner_x + bpad, "y": cy + bpad,
                                "width": bw - bpad * 2, "height": bh - bpad * 2},
                        "text": text, "fontSize": 16, "fontFamily": _font_for_text(text, sub.get("fontFamily")),
                    })
                    self._anchor(sub.get("id"), inner_x, cy, bw, bh)
                    cy += bh + 8
                elif t == "callout":
                    ccolor = sub.get("color", C["blue"])
                    cpad = 10
                    cw = inner_w
                    _cfs = 16
                    _cmc = max(8, int((cw - cpad * 2) / (_cfs * 0.55)))
                    ch = max(44, _est_text_height(text, _cmc, _cfs + 6) + cpad * 2 + 4)
                    self._add({
                        "tool": "ellipse", "color": ccolor,
                        "width": 1.5, "opacity": 0.6,
                        **self._shape_style(sub, ccolor),
                        "points": [{"x": inner_x, "y": cy, "t": 0},
                                   {"x": inner_x + cw, "y": cy + ch, "t": 1}],
                    })
                    self._add({
                        "tool": "plaintext", "color": ccolor,
                        "width": 1, "opacity": 1.0,
                        "points": [{"x": inner_x + cpad, "y": cy + cpad, "t": 0}],
                        "box": {"x": inner_x + cpad, "y": cy + cpad,
                                "width": cw - cpad * 2, "height": ch - cpad * 2},
                        "text": text, "fontSize": 16, "fontFamily": _font_for_text(text, sub.get("fontFamily")),
                    })
                    cy += ch + 8
                else:
                    prefix = "• " if t == "bullet" else ""
                    fs = 17
                    lh = 23
                    h = max(26, _est_text_height(prefix + text, max(10, inner_w // 11), lh) + 4)
                    self._add({
                        "tool": "plaintext", "color": C["ink"],
                        "width": 1, "opacity": 1.0,
                        "points": [{"x": inner_x, "y": cy, "t": 0}],
                        "box": {"x": inner_x, "y": cy, "width": inner_w, "height": h},
                        "text": prefix + text, "fontSize": fs, "fontFamily": _font_for_text(prefix + text, sub.get("fontFamily")),
                    })
                    cy += h + 4

            col_end_ys.append(cy)
            max_y = max(max_y, cy)

        # card 模式：每列加矩形边框
        if card:
            for i, col in enumerate(cols):
                cx = MARGIN_L + i * (col_w + gap)
                card_h = max_y - start_y + card_pad
                bcolor = col.get("color", C["ink"])
                self._add({
                    "tool": "rectangle", "color": bcolor,
                    "width": 1.5, "opacity": 0.55, "lineStyle": "solid",
                    "backgroundStyle": col.get("backgroundStyle", "solid"),
                    "backgroundColor": _resolve_color(col.get("backgroundColor"), "#ffffff"),
                    "borderStyle": col.get("borderStyle", "solid"),
                    "borderColor": _resolve_color(col.get("borderColor"), bcolor),
                    "borderWidth": float(col.get("borderWidth", 1.5)),
                    "points": [{"x": cx, "y": start_y, "t": 0},
                               {"x": cx + col_w, "y": start_y + card_h, "t": 1}],
                })
                self._anchor(col.get("id"), cx, start_y, col_w, card_h)
        else:
            # 普通列间虚线分隔
            for i in range(1, n):
                sx = MARGIN_L + i * (col_w + gap) - gap // 2
                self._add({
                    "tool": "line", "color": C["lgray"],
                    "width": 1, "opacity": 0.3, "lineStyle": "dashed",
                    "points": [{"x": sx, "y": start_y, "t": 0}, {"x": sx, "y": max_y, "t": 1}],
                })

        self.y = max_y + (card_pad + 16 if card else 10)

    def _table(self, item: dict) -> None:
        rows = max(1, int(item.get("tableRows", 3)))
        cols = max(1, int(item.get("tableCols", 3)))
        data = item.get("tableData", [])
        color = _resolve_color(item.get("color"), C["ink"])
        align = item.get("align", "center")
        w = min(int(item.get("width", CONTENT_W)), CONTENT_W)
        row_h = int(item.get("rowHeight", 42))
        h = int(item.get("height", rows * row_h))
        x = MARGIN_L
        if align == "center":
            x = (CANVAS_W - w) // 2
        elif align == "right":
            x = CANVAS_W - MARGIN_R - w
        y = self.y + 8
        self._add({
            "tool": "table", "color": color,
            "width": 1, "opacity": float(item.get("opacity", 1.0)),
            "points": [{"x": x, "y": y, "t": 0}, {"x": x + w, "y": y + h, "t": 1}],
            "box": {"x": x, "y": y, "width": w, "height": h},
            "tableRows": rows,
            "tableCols": cols,
            "tableData": data,
            "fontSize": int(item.get("fontSize", 14)),
            "fontFamily": _font_for_text(data, item.get("fontFamily")),
            "backgroundStyle": item.get("backgroundStyle", "solid"),
            "backgroundColor": _resolve_color(item.get("backgroundColor"), "#ffffff"),
            "borderStyle": item.get("borderStyle", "solid"),
            "borderColor": _resolve_color(item.get("borderColor"), color),
            "borderWidth": float(item.get("borderWidth", 1)),
        })
        self._anchor(item.get("id"), x, y, w, h)
        self.y = y + h + 16

    def _draw_arrows(self) -> None:
        for item in self._pending:
            fa = self.anchors.get(item.get("from", ""))
            ta = self.anchors.get(item.get("to", ""))
            if not fa or not ta:
                continue
            color = item.get("color", C["ink"])
            label = item.get("label", "")

            # 决定连接边：上下 or 左右
            if ta["cy"] - fa["cy"] > 30:          # from 在 to 上方 → 底→顶
                x1, y1 = fa["cx"], fa["y"] + fa["h"]
                x2, y2 = ta["cx"], ta["y"]
            elif fa["cy"] - ta["cy"] > 30:         # from 在 to 下方 → 顶→底
                x1, y1 = fa["cx"], fa["y"]
                x2, y2 = ta["cx"], ta["y"] + ta["h"]
            else:                                   # 水平 → 右→左
                x1, y1 = fa["x"] + fa["w"], fa["cy"]
                x2, y2 = ta["x"], ta["cy"]

            self._add({
                "tool": "arrow", "color": color,
                "width": 2, "opacity": 0.85,
                "lineStyle": item.get("style", "solid"),
                "points": [{"x": x1, "y": y1, "t": 0}, {"x": x2, "y": y2, "t": 1}],
            })
            if label:
                mx = (x1 + x2) // 2 + 8
                my = (y1 + y2) // 2 - 14
                self._add({
                    "tool": "plaintext", "color": color,
                    "width": 1, "opacity": 0.8,
                    "points": [{"x": mx, "y": my, "t": 0}],
                    "box": {"x": mx, "y": my, "width": 140, "height": 28},
                    "text": label, "fontSize": 16, "fontFamily": _font_for_text(label, item.get("fontFamily")),
                })


# ─── SVG 生成器 ───────────────────────────────────────────────────────────────

def _esc(s: object) -> str:
    return str(s).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def _svg_font_family(ff: object | None, text: object = "") -> str:
    """SVG presentation 属性用的 font-family。

    单字体名必须加引号，否则 ``Ma Shan Zheng`` 会被 CSS 解析成 Ma / Shan / Zheng
    三个不存在的字体，最终回退系统默认体。
    """
    name = str(ff).strip() if ff else ""
    if not name:
        name = _font_for_text(text)
    if "," in name:
        return _esc(name)
    return _esc(f'"{name}"')


def _wrap(text: str, max_chars: int) -> list[str]:
    result: list[str] = []
    for line in str(text).split("\n"):
        if not line:
            result.append("")
            continue
        s = line
        while len(s) > max_chars:
            result.append(s[:max_chars])
            s = s[max_chars:]
        result.append(s)
    return result


def _stroke_to_svg(s: dict) -> str:
    tool = s.get("tool", "")
    pts = s.get("points", [])
    if not pts:
        return ""
    p0, pN = pts[0], pts[-1]
    color = s.get("color", "#000000")
    width = s.get("width", 2)
    opacity = s.get("opacity", 1.0)
    line_style = s.get("lineStyle", "solid")

    def dash_attr(w: float) -> str:
        if line_style == "dashed":
            return f' stroke-dasharray="{max(6.0, w*2):.1f} {max(4.0, w*1.5):.1f}"'
        return ""

    def stroke_base() -> str:
        return f'stroke="{_esc(color)}" stroke-width="{width}" stroke-opacity="{opacity}"'

    if tool == "plaintext":
        box = s.get("box")
        text = (s.get("text") or "").strip()
        if not box or not text:
            return ""
        fs = s.get("fontSize", 20)
        ff = _svg_font_family(s.get("fontFamily"), text)
        lh = fs + 6
        mc = max(8, int(box["width"] / max(1, fs * 0.55)))
        lines = _wrap(text, mc)
        ml = max(1, int((box["height"] - 4) / lh))
        lines = lines[:ml]
        
        # 居中对齐排版
        total_lines = len(lines)
        text_h = total_lines * lh
        bx, by, bw, bh = box["x"], box["y"], box["width"], box["height"]
        start_y = by + (bh - text_h) / 2 + fs - 2
        center_x = bx + bw / 2
        
        tspans = "".join(
            f'<tspan x="{center_x:.1f}" dy="{0 if i == 0 else lh}">{_esc(line)}</tspan>'
            for i, line in enumerate(lines)
        )
        return (
            f'<text x="{center_x:.1f}" y="{start_y:.1f}" '
            f'fill="{_esc(color)}" fill-opacity="{opacity}" '
            f'font-size="{fs}" font-family="{ff}" text-anchor="middle">{tspans}</text>'
        )

    elif tool == "line":
        x1, y1 = p0["x"], p0["y"]
        x2, y2 = pN["x"], pN["y"]
        return (
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'{stroke_base()} fill="none" stroke-linecap="round"{dash_attr(width)}/>'
        )

    elif tool == "arrow":
        x1, y1 = p0["x"], p0["y"]
        x2, y2 = pN["x"], pN["y"]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < 1:
            return ""
        hl = max(12.0, float(width) * 4)
        ux, uy = dx / length, dy / length
        px, py = -uy, ux
        as_ = hl * 0.4
        ax1, ay1 = x2 - ux * hl + px * as_, y2 - uy * hl + py * as_
        ax2, ay2 = x2 - ux * hl - px * as_, y2 - uy * hl - py * as_
        return (
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'{stroke_base()} fill="none" stroke-linecap="round"/>'
            f'<polygon points="{x2:.1f},{y2:.1f} {ax1:.1f},{ay1:.1f} {ax2:.1f},{ay2:.1f}" '
            f'fill="{_esc(color)}" fill-opacity="{opacity}"/>'
        )

    elif tool == "rectangle":
        x = min(p0["x"], pN["x"])
        y = min(p0["y"], pN["y"])
        w = abs(pN["x"] - p0["x"])
        h = abs(pN["y"] - p0["y"])
        
        # 边框设置
        b_style = s.get("borderStyle", "solid")
        if b_style == "none":
            stroke_val = "none"
            stroke_width_val = 0
        else:
            stroke_val = _esc(s.get("borderColor") or color)
            stroke_width_val = s.get("borderWidth", width)
        
        stroke_dash = ""
        if b_style == "dashed":
            stroke_dash = ' stroke-dasharray="5 5"'
        elif b_style == "dotted":
            stroke_dash = ' stroke-dasharray="2 2"'

        # 背景设置
        bg_style = s.get("backgroundStyle", "solid" if s.get("fill") else "none")
        fill_val = "none"
        pattern_el = ""
        bg_color = _esc(s.get("backgroundColor") or s.get("fill") or "#ffe77a")
        if bg_style == "solid":
            fill_val = bg_color
        elif bg_style == "grid":
            fill_val = f"url(#py-grid-{s['id']})"
            pattern_el = (
                f'<pattern id="py-grid-{s["id"]}" width="8" height="8" patternUnits="userSpaceOnUse">'
                f'<path d="M 8 0 L 0 0 0 8" fill="none" stroke="{bg_color}" stroke-width="0.5"/>'
                f'</pattern>'
            )
        elif bg_style == "slash":
            fill_val = f"url(#py-slash-{s['id']})"
            pattern_el = (
                f'<pattern id="py-slash-{s["id"]}" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
                f'<line x1="0" y1="0" x2="0" y2="10" stroke="{bg_color}" stroke-width="1.5"/>'
                f'</pattern>'
            )
        
        rect_svg = (
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
            f'fill="{fill_val}" stroke="{stroke_val}" stroke-width="{stroke_width_val}" '
            f'stroke-opacity="{opacity}" rx="8" ry="8"{stroke_dash}/>'
        )
        if pattern_el:
            return f'<g opacity="{opacity}"><defs>{pattern_el}</defs>{rect_svg}</g>'
        return f'<g opacity="{opacity}">{rect_svg}</g>'

    elif tool == "ellipse":
        cx = (p0["x"] + pN["x"]) / 2
        cy = (p0["y"] + pN["y"]) / 2
        rx = abs(pN["x"] - p0["x"]) / 2
        ry = abs(pN["y"] - p0["y"]) / 2
        
        # 边框设置
        b_style = s.get("borderStyle", "solid")
        if b_style == "none":
            stroke_val = "none"
            stroke_width_val = 0
        else:
            stroke_val = _esc(s.get("borderColor") or color)
            stroke_width_val = s.get("borderWidth", width)
        
        stroke_dash = ""
        if b_style == "dashed":
            stroke_dash = ' stroke-dasharray="5 5"'
        elif b_style == "dotted":
            stroke_dash = ' stroke-dasharray="2 2"'

        # 背景设置
        bg_style = s.get("backgroundStyle", "solid" if s.get("fill") else "none")
        fill_val = "none"
        pattern_el = ""
        bg_color = _esc(s.get("backgroundColor") or s.get("fill") or "#ffe77a")
        if bg_style == "solid":
            fill_val = bg_color
        elif bg_style == "grid":
            fill_val = f"url(#py-grid-{s['id']})"
            pattern_el = (
                f'<pattern id="py-grid-{s["id"]}" width="8" height="8" patternUnits="userSpaceOnUse">'
                f'<path d="M 8 0 L 0 0 0 8" fill="none" stroke="{bg_color}" stroke-width="0.5"/>'
                f'</pattern>'
            )
        elif bg_style == "slash":
            fill_val = f"url(#py-slash-{s['id']})"
            pattern_el = (
                f'<pattern id="py-slash-{s["id"]}" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
                f'<line x1="0" y1="0" x2="0" y2="10" stroke="{bg_color}" stroke-width="1.5"/>'
                f'</pattern>'
            )
            
        ellipse_svg = (
            f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" '
            f'fill="{fill_val}" stroke="{stroke_val}" stroke-width="{stroke_width_val}" '
            f'stroke-opacity="{opacity}"{stroke_dash}/>'
        )
        if pattern_el:
            return f'<g opacity="{opacity}"><defs>{pattern_el}</defs>{ellipse_svg}</g>'
        return f'<g opacity="{opacity}">{ellipse_svg}</g>'

    elif tool == "text":    # 便利贴
        box = s.get("box")
        text = (s.get("text") or "").strip() or "便利贴"
        if not box:
            return ""
        bx, by, bw, bh = box["x"], box["y"], box["width"], box["height"]
        fs = int(s.get("fontSize", 14))
        ff = _svg_font_family(s.get("fontFamily"), text)
        lh = fs + 6
        mc = max(8, int((bw - 24) / max(1, fs * 0.6)))
        lines = _wrap(text, mc)
        ml = max(1, int((bh - 18) / lh))
        lines = lines[:ml]
        
        # 背景和边框自定义
        bg_style = s.get("backgroundStyle", "solid")
        bg_color = _esc(s.get("backgroundColor") or "#ffe77a")
        b_style = s.get("borderStyle", "solid")
        stroke_val = _esc(s.get("borderColor") or "#d8b23d") if b_style != "none" else "none"
        stroke_width_val = s.get("borderWidth", 1) if b_style != "none" else 0
        stroke_dash = ' stroke-dasharray="5 5"' if b_style == "dashed" else (' stroke-dasharray="2 2"' if b_style == "dotted" else "")
        
        fill_val = "none"
        pattern_el = ""
        if bg_style == "solid":
            fill_val = bg_color
        elif bg_style == "grid":
            fill_val = f"url(#py-grid-{s['id']})"
            pattern_el = (
                f'<pattern id="py-grid-{s["id"]}" width="8" height="8" patternUnits="userSpaceOnUse">'
                f'<path d="M 8 0 L 0 0 0 8" fill="none" stroke="{bg_color}" stroke-width="0.5"/>'
                f'</pattern>'
            )
        elif bg_style == "slash":
            fill_val = f"url(#py-slash-{s['id']})"
            pattern_el = (
                f'<pattern id="py-slash-{s["id"]}" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
                f'<line x1="0" y1="0" x2="0" y2="10" stroke="{bg_color}" stroke-width="1.5"/>'
                f'</pattern>'
            )

        # 居中对齐排版
        total_lines = len(lines)
        text_h = total_lines * lh
        start_y = by + (bh - text_h) / 2 + fs - 2
        center_x = bx + bw / 2
        
        tspans = "".join(
            f'<tspan x="{center_x:.1f}" dy="{0 if i == 0 else lh}">{_esc(line)}</tspan>'
            for i, line in enumerate(lines)
        )
        
        rect_el = (
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" '
            f'fill="{fill_val}" stroke="{stroke_val}" stroke-width="{stroke_width_val}" '
            f'rx="8" ry="8"{stroke_dash}/>'
        )
        text_el = (
            f'<text x="{center_x:.1f}" y="{start_y:.1f}" fill="#2d2a1f" '
            f'font-size="{fs}" font-family="{ff}" text-anchor="middle">{tspans}</text>'
        )
        
        defs_el = f"<defs>{pattern_el}</defs>" if pattern_el else ""
        return (
            f'<g opacity="{opacity}">'
            f'{defs_el}'
            f'{rect_el}'
            f'{text_el}'
            f'</g>'
        )

    elif tool == "table":
        box = s.get("box")
        if not box:
            return ""
        bx, by, bw, bh = box["x"], box["y"], box["width"], box["height"]
        rows = s.get("tableRows", 3)
        cols_count = s.get("tableCols", 3)
        data = s.get("tableData", [])
        
        row_h = bh / rows
        col_w = bw / cols_count
        
        # 边框与背景样式
        b_style = s.get("borderStyle", "solid")
        stroke_val = _esc(s.get("borderColor") or color) if b_style != "none" else "none"
        stroke_width_val = s.get("borderWidth", 1) if b_style != "none" else 0
        stroke_dash = ' stroke-dasharray="5 5"' if b_style == "dashed" else (' stroke-dasharray="2 2"' if b_style == "dotted" else "")
        
        bg_style = s.get("backgroundStyle", "none")
        bg_color = _esc(s.get("backgroundColor") or "#ffffff")
        fill_val = "none"
        pattern_el = ""
        if bg_style == "solid":
            fill_val = bg_color
        elif bg_style == "grid":
            fill_val = f"url(#py-grid-{s['id']})"
            pattern_el = (
                f'<pattern id="py-grid-{s["id"]}" width="8" height="8" patternUnits="userSpaceOnUse">'
                f'<path d="M 8 0 L 0 0 0 8" fill="none" stroke="{bg_color}" stroke-width="0.5"/>'
                f'</pattern>'
            )
        elif bg_style == "slash":
            fill_val = f"url(#py-slash-{s['id']})"
            pattern_el = (
                f'<pattern id="py-slash-{s["id"]}" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
                f'<line x1="0" y1="0" x2="0" y2="10" stroke="{bg_color}" stroke-width="1.5"/>'
                f'</pattern>'
            )

        # 外框
        svg_parts = []
        if pattern_el:
            svg_parts.append(f"<defs>{pattern_el}</defs>")
            
        svg_parts.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" '
            f'fill="{fill_val}" stroke="{stroke_val}" stroke-width="{stroke_width_val}" '
            f'rx="8" ry="8"{stroke_dash}/>'
        )
        
        # 内线
        if b_style != "none":
            # 水平线
            for r in range(1, rows):
                ly = by + r * row_h
                svg_parts.append(
                    f'<line x1="{bx:.1f}" y1="{ly:.1f}" x2="{bx+bw:.1f}" y2="{ly:.1f}" '
                    f'stroke="{stroke_val}" stroke-width="{stroke_width_val}"{stroke_dash}/>'
                )
            # 垂直线
            for c in range(1, cols_count):
                lx = bx + c * col_w
                svg_parts.append(
                    f'<line x1="{lx:.1f}" y1="{by:.1f}" x2="{lx:.1f}" y2="{by+bh:.1f}" '
                    f'stroke="{stroke_val}" stroke-width="{stroke_width_val}"{stroke_dash}/>'
                )
                
        # 填充单元格文字
        cell_fs = s.get("fontSize", 14)
        cell_ff = _svg_font_family(s.get("fontFamily"), data)
        cell_lh = cell_fs + 4
        cell_mc = max(4, int((col_w - 8) / (cell_fs * 0.6)))
        
        for r in range(rows):
            for c in range(cols_count):
                if r < len(data) and c < len(data[r]) and data[r][c]:
                    cell_text = str(data[r][c]).strip()
                    if not cell_text:
                        continue
                    lines = _wrap(cell_text, cell_mc)
                    max_lines = max(1, int((row_h - 4) / cell_lh))
                    lines = lines[:max_lines]
                    
                    cell_cx = bx + c * col_w + col_w / 2
                    cell_cy = by + r * row_h + row_h / 2
                    
                    # 垂直中点
                    cell_text_h = len(lines) * cell_lh
                    cell_start_y = cell_cy - cell_text_h / 2 + cell_fs - 1
                    
                    tspans = "".join(
                        f'<tspan x="{cell_cx:.1f}" dy="{0 if i == 0 else cell_lh}">{_esc(line)}</tspan>'
                        for i, line in enumerate(lines)
                    )
                    svg_parts.append(
                        f'<text x="{cell_cx:.1f}" y="{cell_start_y:.1f}" fill="{_esc(color)}" '
                        f'font-size="{cell_fs}" font-family="{cell_ff}" text-anchor="middle">{tspans}</text>'
                    )
                    
        return f'<g opacity="{opacity}">{"".join(svg_parts)}</g>'

    elif tool == "curve":
        if len(pts) < 2:
            return ""
        if len(pts) == 2:
            path = f"M {pts[0]['x']:.1f} {pts[0]['y']:.1f} L {pts[1]['x']:.1f} {pts[1]['y']:.1f}"
        else:
            ext = [pts[0]] + pts + [pts[-1]]
            parts = [f"M {pts[0]['x']:.1f} {pts[0]['y']:.1f}"]
            for i in range(1, len(ext) - 2):
                a, b, c, d = ext[i-1], ext[i], ext[i+1], ext[i+2]
                cp1x = b["x"] + (c["x"] - a["x"]) / 6
                cp1y = b["y"] + (c["y"] - a["y"]) / 6
                cp2x = c["x"] - (d["x"] - b["x"]) / 6
                cp2y = c["y"] - (d["y"] - b["y"]) / 6
                parts.append(
                    f"C {cp1x:.1f} {cp1y:.1f},{cp2x:.1f} {cp2y:.1f},{c['x']:.1f} {c['y']:.1f}"
                )
            path = " ".join(parts)
        return (
            f'<path d="{_esc(path)}" fill="none" {stroke_base()} '
            f'stroke-linecap="round" stroke-linejoin="round"{dash_attr(width)}/>'
        )

    elif tool == "image":
        box = s.get("box")
        src = s.get("src", "")
        if not box or not src:
            return ""
        bx, by, bw, bh = box["x"], box["y"], box["width"], box["height"]
        rot = s.get("rotation")
        img = (
            f'<image href="{_esc(src)}" x="{bx:.1f}" y="{by:.1f}" '
            f'width="{bw:.1f}" height="{bh:.1f}" opacity="{opacity}" preserveAspectRatio="none"/>'
        )
        if rot:
            gcx, gcy = bx + bw / 2, by + bh / 2
            return f'<g transform="rotate({rot}, {gcx:.1f}, {gcy:.1f})">{img}</g>'
        return img

    return ""


def _doc_to_svg(doc: dict) -> str:
    w = doc["canvas"]["base_width"]
    h = doc["canvas"]["content_height"]
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">']
    for s in doc["strokes"]:
        elem = _stroke_to_svg(s)
        if elem:
            parts.append(elem)
    parts.append("</svg>")
    return "\n".join(parts)


# ─── LangChain Tool ───────────────────────────────────────────────────────────

@tool
def create_handwriting_note(
    title: str,
    layout_json: str,
    paper: str = "grid",
    tags: list[str] | None = None,
    folder: str = "",
    font_family: str = "",
) -> str:
    """创建手写风格视觉笔记，在手写画布上生成语义化排版内容。

    使用时机：用户要求「手写笔记」「视觉笔记」「思维导图式笔记」「结构化图示」时使用。
    无需生成像素坐标，只需描述语义结构（hero/card_grid/process/h1/h2/bullet/box/callout/arrow 等），布局由引擎自动计算。

    Args:
        title: 笔记标题
        layout_json: JSON字符串，格式为 {"items":[...]}。
            元素类型: h1(大标题+下划线), h2(次级标题,支持id/color/size/fontFamily), bullet(圆点要点,支持id/color/size/fontFamily),
            p(段落), highlight(荧光笔高亮条,color:yellow/green/pink/blue/orange/purple), note(便利贴,side:left/right/center,支持fontFamily),
            box(矩形框,支持id/backgroundStyle/borderStyle/fontFamily), callout(椭圆圈住,align:left/center), image(图片,src为URL或空串占位,caption,width),
            hero(信息图封面，title/subtitle/kicker/badges), card_grid(卡片网格，title/columns/cards[{icon,title,text,color,id}]),
            process(横向步骤流，title/steps[{number,title,text,color,id}]), table(表格,支持tableRows/tableCols/tableData/fontFamily),
            feature_panel（遗留快捷模板，仅当用户明确要求左卡片栈+右媒体时使用），
            panel(通用递归容器，layout:row/column/grid，children 可嵌套 panel/card/media/text，ratios 定义横向比例)。
            arrow(from/to/label连接命名元素), divider(水平分隔线), columns(多列,含columns数组各列items)。
            根 JSON 可选 theme（violet/ocean/warm；整页统一主题，默认 violet）和 font_scheme（mixed/playful/editorial；按标题/分区/正文/标签分配内置字体，默认 mixed）。
            文字元素均可设 fontFamily（如 "Wawati SC"/"娃娃体"、"Ma Shan Zheng"/"马善政"、"Caveat"）。
            完整用法示例和视觉排版原则见 handwriting-notes 技能（未加载时先调用 load_skill("handwriting-notes")）。
        paper: 底纹样式 grid/lined/dot/cornell
        tags: 标签列表
        folder: vault子目录
        font_family: 整篇默认字体。用户指定「用娃娃体/马善政/行楷…」时传入；会应用到未单独设 fontFamily 的文字元素。
            常用别名：娃娃体→Wawati SC，马善政→Ma Shan Zheng，行楷→STXingkai，楷体→Kaiti SC；也可直接传系统字体族名。
            留空则中文默认 Ma Shan Zheng、英文默认 Caveat。
    """

    try:
        # 解析 layout
        try:
            raw = json.loads(layout_json)
        except json.JSONDecodeError as exc:
            return f"layout_json 格式错误：{exc}"
        items: list[dict] = raw if isinstance(raw, list) else raw.get("items", [])
        if not items:
            return "layout_json 中没有找到 items 元素"

        # layout 根级 fontFamily / font_family 也可作为整篇默认
        root_font = font_family or (
            raw.get("fontFamily") or raw.get("font_family") if isinstance(raw, dict) else ""
        )
        items = _apply_default_font(items, root_font or None)
        items = _resolve_images(items, folder)

        # Layout → strokes + canvas height
        engine = LayoutEngine(
            str(raw.get("theme", "violet")) if isinstance(raw, dict) else "violet",
            str(raw.get("font_scheme", raw.get("fontScheme", "mixed"))) if isinstance(raw, dict) else "mixed",
        )
        strokes, canvas_h = engine.layout_all(items)

        now = datetime.now(timezone.utc)
        ann_id = f"ann-{now.strftime('%Y%m%d%H%M%S000')}"
        content_hash = "sha256:" + hashlib.sha256(
            json.dumps(items, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()

        ann_doc: dict = {
            "version": 1,
            "note_id": "",
            "annotation_id": ann_id,
            "content_hash": content_hash,
            "canvas": {
                "coordinate_space": "editor-content",
                "base_width": CANVAS_W,
                "content_height": canvas_h,
            },
            "strokes": strokes,
        }

        svg_content = _doc_to_svg(ann_doc)
        saved = host_client.save_handwriting_note(
            title=title,
            annotation_json=json.dumps(ann_doc, ensure_ascii=False),
            annotation_svg=svg_content,
            content_hash=content_hash,
            folder=folder,
            paper=paper,
            tags=tags,
            annotation_id=ann_id,
        )
        note_id = str(saved.get("note_id", ""))
        return (
            f"手写笔记已创建：{note_id}\n"
            f"元素数量：{len(strokes)} 个\n"
            f"画布高度：{canvas_h}px"
        )

    except ValueError as exc:
        return str(exc)
    except Exception as exc:
        return f"创建失败: {exc}"
