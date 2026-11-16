"""终端降级渲染：A2UI 界面、工具输出与超长文本。

GUI 用 Material 3 渲染 ``render_ui`` 生成的界面；终端没有浏览器，所以这里把
surface 的组件树**读成带结构的文本**（标题 + 条目编号 + 关键字段 + 选项序号），
而不是静默丢弃——「界面内容看不见」和「界面不存在」是两件不同的事。

同时负责工具输出的截断，避免一次 tool_end 把整个终端刷掉。
"""

from __future__ import annotations

from typing import Any

MAX_TOOL_OUTPUT_CHARS = 2000
MAX_SURFACE_LINES = 60
MAX_TABLE_ROWS = 12


def clip(text: str, limit: int = MAX_TOOL_OUTPUT_CHARS) -> str:
    """超长文本截断并在尾部说明原始长度（可用 /events 或 GUI 看全量）。"""
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n…（已截断，原文 {len(text)} 字符）"


def _resolve(value: Any, data_model: dict) -> str:
    """解析 A2UI 的绑定值：``{"path": "/a/b"}`` 取数据模型，远端绑定给占位说明。"""
    if isinstance(value, dict):
        if "path" in value:
            return _resolve(_lookup(data_model, str(value.get("path") or "")), data_model)
        if "source" in value:
            return f"（实时值：{value.get('source')}）"
        return ""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    return str(value)


def _lookup(data_model: Any, pointer: str) -> Any:
    node: Any = data_model
    for part in [p for p in pointer.split("/") if p]:
        if isinstance(node, dict):
            node = node.get(part)
        elif isinstance(node, list):
            try:
                node = node[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return node


def _rows_text(rows: Any, data_model: dict) -> list[str]:
    lines: list[str] = []
    if isinstance(rows, dict):
        rows = _lookup(data_model, str(rows.get("path") or "")) or []
    if not isinstance(rows, list):
        return lines
    for index, row in enumerate(rows[:MAX_TABLE_ROWS]):
        if isinstance(row, list):
            lines.append("  " + " | ".join(_resolve(cell, data_model) for cell in row))
        elif isinstance(row, dict):
            lines.append("  " + " | ".join(f"{k}={_resolve(v, data_model)}" for k, v in row.items()))
        else:
            lines.append(f"  {index + 1}. {_resolve(row, data_model)}")
    if len(rows) > MAX_TABLE_ROWS:
        lines.append(f"  …（共 {len(rows)} 行，已显示前 {MAX_TABLE_ROWS} 行）")
    return lines


class _SurfaceRenderer:
    def __init__(self, surface: dict) -> None:
        self.surface = surface
        self.data_model = surface.get("data_model") or {}
        self.components: dict[str, dict] = {
            str(item.get("id")): item
            for item in (surface.get("components") or [])
            if isinstance(item, dict) and item.get("id") is not None
        }
        self.lines: list[str] = []
        self.budget = MAX_SURFACE_LINES

    def render(self) -> list[str]:
        root = self.components.get("root")
        if root is None:
            for component in list(self.components.values())[:MAX_SURFACE_LINES]:
                self._walk(component, 0)
                if self.budget <= 0:
                    break
            self.lines.append("（surface 没有 root 组件，已按条目顺序展开）")
            return self.lines
        self._walk(root, 0)
        return self.lines

    # ── 组件分派 ────────────────────────────────────────────────────────────

    def _walk(self, component: Any, depth: int) -> None:
        if self.budget <= 0:
            return
        if isinstance(component, str):
            component = self.components.get(component)
        if not isinstance(component, dict):
            return
        self.budget -= 1
        kind = str(component.get("component") or "")
        props = component.get("props") or {}
        handler = getattr(self, f"_c_{kind}", None)
        children = props.get("children") if isinstance(props, dict) else None
        if handler is not None:
            handler(props, depth)
        elif kind:
            self._push(f"（未支持的组件：{kind}）", depth)
        for child in children or []:
            if isinstance(child, str) and depth < 6:
                self._walk(child, depth + 1)

    def _push(self, text: str, depth: int) -> None:
        if not text or self.budget <= 0:
            return
        self.lines.append("  " * min(depth, 4) + text)

    def _child_links(self, props: dict, depth: int) -> None:
        for child in props.get("children") or []:
            self._walk(child, depth + 1)

    # ── 具体组件 ────────────────────────────────────────────────────────────

    def _c_Text(self, props: dict, depth: int) -> None:
        text = _resolve(props.get("text"), self.data_model)
        variant = str(props.get("variant") or "body")
        if variant in ("title", "headline") and text:
            self._push(f"【{text}】", depth)
        else:
            self._push(text, depth)

    def _c_Icon(self, props: dict, depth: int) -> None:
        return

    def _c_Divider(self, props: dict, depth: int) -> None:
        self._push("—" * 20, depth)

    def _c_Image(self, props: dict, depth: int) -> None:
        alt = _resolve(props.get("alt"), self.data_model) or "图片"
        src = _resolve(props.get("src"), self.data_model)
        self._push(f"[图片] {alt}" + (f"（{src}）" if src and not src.startswith("（") else ""), depth)

    def _c_Avatar(self, props: dict, depth: int) -> None:
        name = _resolve(props.get("name"), self.data_model)
        if name:
            self._push(f"[头像] {name}", depth)

    def _c_Chip(self, props: dict, depth: int) -> None:
        label = _resolve(props.get("label"), self.data_model)
        if label:
            self._push(f"[{label}]", depth)

    def _c_Stat(self, props: dict, depth: int) -> None:
        label = _resolve(props.get("label"), self.data_model)
        value = _resolve(props.get("value"), self.data_model)
        hint = _resolve(props.get("hint"), self.data_model)
        text = f"{label}：{value}" if label else value
        if hint:
            text = f"{text}（{hint}）"
        self._push(text, depth)

    def _c_Link(self, props: dict, depth: int) -> None:
        label = _resolve(props.get("label"), self.data_model) or "链接"
        href = _resolve(props.get("href"), self.data_model)
        self._push(f"{label} → {href}", depth)

    def _c_Button(self, props: dict, depth: int) -> None:
        label = _resolve(props.get("label"), self.data_model)
        if label:
            self._push(f"[按钮] {label}（终端不渲染提交按钮）", depth)

    def _c_TextField(self, props: dict, depth: int) -> None:
        label = _resolve(props.get("label"), self.data_model) or "输入"
        self._push(f"{label}：____（终端不渲染表单控件）", depth)

    def _c_Progress(self, props: dict, depth: int) -> None:
        label = _resolve(props.get("label"), self.data_model)
        value = _resolve(props.get("value"), self.data_model)
        self._push(f"{label} {value}%".strip(), depth)

    def _c_DataTable(self, props: dict, depth: int) -> None:
        columns = props.get("columns") or []
        caption = _resolve(props.get("caption"), self.data_model)
        if caption:
            self._push(caption, depth)
        if columns:
            self._push(" | ".join(_resolve(c, self.data_model) for c in columns), depth)
        for line in _rows_text(props.get("rows"), self.data_model):
            self._push(line.strip(), depth)

    def _c_NewsItem(self, props: dict, depth: int) -> None:
        headline = _resolve(props.get("headline"), self.data_model)
        summary = _resolve(props.get("summary"), self.data_model)
        source = _resolve(props.get("source"), self.data_model)
        url = _resolve(props.get("url"), self.data_model)
        time_text = _resolve(props.get("time"), self.data_model)
        meta = " · ".join(item for item in (source, time_text) if item)
        self._push(f"· {headline}" + (f"（{meta}）" if meta else ""), depth)
        if summary:
            self._push(summary, depth + 1)
        if url:
            self._push(url, depth + 1)

    def _c_EntityItem(self, props: dict, depth: int) -> None:
        title = _resolve(props.get("title"), self.data_model)
        subtitle = _resolve(props.get("subtitle"), self.data_model)
        self._push(f"· {title}" + (f" — {subtitle}" if subtitle else ""), depth)
        for attr in props.get("attributes") or []:
            if isinstance(attr, (list, tuple)) and attr:
                label = _resolve(attr[0], self.data_model)
                value = _resolve(attr[1], self.data_model) if len(attr) > 1 else ""
                self._push(f"{label}：{value}", depth + 1)
        self._child_links(props, depth)

    def _c_ChoiceGroup(self, props: dict, depth: int) -> None:
        label = _resolve(props.get("label"), self.data_model)
        if label:
            self._push(label, depth)
        selected = _resolve(props.get("selected"), self.data_model)
        descriptions = props.get("descriptions") or []
        for index, option in enumerate(props.get("options") or [], start=1):
            text = _resolve(option, self.data_model)
            mark = "（当前）" if text and text == selected else ""
            note = ""
            if isinstance(descriptions, list) and index - 1 < len(descriptions):
                note = _resolve(descriptions[index - 1], self.data_model)
            self._push(f"{index}) {text}{mark}" + (f" — {note}" if note else ""), depth)
        self._push("（终端里请直接回复序号或描述你的选择）", depth + 1)

    def _c_Section(self, props: dict, depth: int) -> None:
        title = _resolve(props.get("title"), self.data_model)
        subtitle = _resolve(props.get("subtitle"), self.data_model)
        if title:
            self._push(f"◆ {title}", depth)
        if subtitle:
            self._push(subtitle, depth + 1)
        self._child_links(props, depth)

    def _c_Card(self, props: dict, depth: int) -> None:
        title = _resolve(props.get("title"), self.data_model)
        if title:
            self._push(f"▪ {title}", depth)
        self._child_links(props, depth)

    def _c_List(self, props: dict, depth: int) -> None:
        self._child_links(props, depth)

    def _c_Row(self, props: dict, depth: int) -> None:
        self._child_links(props, depth)

    def _c_Column(self, props: dict, depth: int) -> None:
        self._child_links(props, depth)

    def _c_Form(self, props: dict, depth: int) -> None:
        self._child_links(props, depth)
        self._push("（终端不支持表单提交，请用文字回答）", depth + 1)

    def _c_Tabs(self, props: dict, depth: int) -> None:
        titles = props.get("titles") or []
        selected = props.get("selected")
        try:
            active = int(selected or 0)
        except (TypeError, ValueError):
            active = 0
        if titles:
            self._push("标签：" + " / ".join(_resolve(t, self.data_model) for t in titles), depth)
        children = props.get("children") or []
        if children and 0 <= active < len(children):
            self._walk(children[active], depth + 1)


def surface_text(surface: Any) -> str:
    """把 ``render_ui`` 的 ui_surface 渲染成终端可读文本。"""
    if not isinstance(surface, dict):
        return ""
    if surface.get("deleted"):
        return f"[界面已删除] {surface.get('surface_id') or ''}".strip()
    header: list[str] = []
    title = str(surface.get("title") or "").strip()
    summary = str(surface.get("summary") or "").strip()
    if title:
        header.append(f"[界面] {title}")
    if summary:
        header.append(summary)
    body = _SurfaceRenderer(surface).render()
    if len(body) >= MAX_SURFACE_LINES:
        body = body[:MAX_SURFACE_LINES] + [f"…（界面较大，已显示前 {MAX_SURFACE_LINES} 行；完整内容请在 GUI 查看）"]
    return "\n".join(header + body).strip()


def extract_surface(tool_output: Any) -> dict | None:
    """从 ``render_ui`` 的工具输出里取出 ``ui_surface``（输出是 JSON 字符串）。"""
    import json

    payload = tool_output
    if isinstance(payload, str):
        text = payload.strip()
        if not text.startswith("{"):
            return None
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return None
    if not isinstance(payload, dict):
        return None
    surface = payload.get("ui_surface")
    return surface if isinstance(surface, dict) else None


#: Host 中介工具 → 终端里给用户看的能力名。这些工具的执行体在 Host（Rust）侧：
#: 截屏/摄像头要走桌面会话，A2UI 原生渲染要有浏览器，app 控制/数据库/项目工作区要走
#: Host 的受管通道。独立 sidecar 没有 Host token，它们必然失败——但用户不该只看到
#: 一段连接错误，应该看到「回 GUI」这一句。
HOST_ONLY_TOOLS: dict[str, str] = {
    "capture_screen": "截屏",
    "inspect_screen": "截屏",
    "capture_camera": "摄像头",
    "inspect_camera": "摄像头",
    "open_view": "打开应用页面",
    "get_app_state": "读取应用状态",
    "open_settings_tab": "打开设置页",
    "open_workspace_file": "打开工作区文件",
    "get_app_config": "读取应用配置",
    "render_ui": "A2UI 原生渲染",
}

#: 兜底：不认识的工具，靠错误文本认出「这是 Host 侧不可达」。
HOST_FAILURE_MARKERS: tuple[str, ...] = (
    "TLB_HOST_TOKEN",
    "host_client",
    "Host 未",
    "Host 不可用",
    "无法连接 Host",
    "host 不可用",
    "host_unavailable",
    "host not available",
    "ConnectError",
    "Connection refused",
)


def host_only_hint(tool_name: str, output: str) -> str | None:
    """Host 中介工具失败时的一行降级说明；不是这类失败则返回 ``None``。

    调用方只在 ``tool_end`` 判定为失败时调用，所以这里不必再判断成败。
    """
    label = HOST_ONLY_TOOLS.get(tool_name)
    if label is None:
        if not any(marker in (output or "") for marker in HOST_FAILURE_MARKERS):
            return None
        label = "该能力"
    return f"终端独立模式不支持{label}，请回 GUI。"


#: 路径边界拒绝：读写越出工作区根时，工具层（``core/path_boundary`` / ``files._safe_any``）
#: 返回的既有英文短语。工具层属于 Host 写保护清单，**不在这里改**；终端负责把它翻成
#: 一句人话，并让工具卡保持「失败」的样子，而不是看起来像写成功了。
PATH_REFUSAL_MARKERS: tuple[str, ...] = (
    "invalid path: parent traversal is not allowed",
    "path outside vault and trusted roots",
    "path outside vault",
    "path_outside_workspace",
)


def is_path_refusal(output: str) -> bool:
    """工具输出是否是「越界路径被拒绝」（用于把工具卡标记为失败）。"""
    text = output or ""
    return any(marker in text for marker in PATH_REFUSAL_MARKERS)


def path_boundary_hint(
    tool_name: str, output: str, workspace: str = ""
) -> str | None:
    """越界读写的**人话提示**；不是这类结果则返回 ``None``。"""
    if not is_path_refusal(output):
        return None
    if tool_name in ("write_file", "edit_file"):
        action = "写入"
    elif tool_name in ("read_file", "search_files", "list_dir"):
        action = "读取"
    else:
        action = "访问"
    where = f"（工作区：{workspace}）" if workspace else ""
    return (
        f"越界{action}被拒绝：终端只能{action}工作区内的路径{where}。"
        "请改用工作区内的相对路径（如 notes/plan.md）；"
        "不要用 ../、工作区外的绝对路径或指向工作区外的符号链接。"
    )


def tool_params_text(params: Any) -> str:
    """工具入参的一行摘要（卡片标题用）。"""
    if not isinstance(params, dict) or not params:
        return ""
    parts: list[str] = []
    for key, value in params.items():
        text = value if isinstance(value, str) else str(value)
        text = " ".join(text.split())
        if len(text) > 60:
            text = f"{text[:60]}…"
        parts.append(f"{key}={text}")
        if len(parts) >= 3:
            break
    return " ".join(parts)
