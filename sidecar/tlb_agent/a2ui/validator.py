"""A2UI catalog 级校验与**原子**应用（第二道闸门）。

一次 `render_ui` 调用里的多条消息要么全部生效，要么一条都不生效：
校验失败时不提交、不推进 revision，模型重试不会留下半成品界面。
"""

from __future__ import annotations

import copy
import ipaddress
import json
import re
from typing import Any
from urllib.parse import urlsplit

from tlb_agent.a2ui.action import ACTION_NAME_RE, check_context, check_local_action
from tlb_agent.a2ui.catalog import CATALOG_ID, COMMON_PROPS, COMPONENTS, LIMITS, THEME_PACKS
from tlb_agent.a2ui.envelope import validate_envelope, validation_error
from tlb_agent.a2ui.store import SurfaceStore

_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_POINTER_RE = re.compile(r"^(?:/(?:[^/~]|~[01])*)*$")


# ── 属性校验 ────────────────────────────────────────────────────────────────

def _named(label: str, text: str) -> str:
    return f"{label}：{text}" if label else text


def _check_enum(value: Any, spec: dict[str, Any], path: str, errors: list[dict[str, str]], label: str = "") -> None:
    values = spec.get("values") or []
    if value not in values:
        errors.append(validation_error(_named(label, f"只能是 {' / '.join(map(str, values))} 之一"), path=path))


def _check_string(value: Any, spec: dict[str, Any], path: str, errors: list[dict[str, str]], label: str = "") -> None:
    if not isinstance(value, str):
        errors.append(validation_error(_named(label, "必须是字符串"), path=path))
        return
    minimum = int(spec.get("minLength") or 0)
    if minimum and len(value.strip()) < minimum:
        errors.append(validation_error(_named(label, "不能为空"), path=path))
    limit = int(spec.get("maxLength") or 0)
    if limit and len(value) > limit:
        errors.append(validation_error(_named(label, f"长度不能超过 {limit}"), path=path))


def _check_url(value: Any, spec: dict[str, Any], path: str, errors: list[dict[str, str]], label: str = "") -> None:
    _check_string(value, spec, path, errors, label)
    if not isinstance(value, str) or not value or re.search(r"\s", value):
        errors.append(validation_error(_named(label, "必须是完整的 http/https 地址"), path=path))
        return
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
        port = parsed.port
        if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password:
            raise ValueError("invalid URL")
        if host == "localhost" or host.endswith((".local", ".localhost", ".internal")) or "." not in host or port == 0:
            raise ValueError("local URL")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None:
            raise ValueError("literal IP")
    except ValueError:
        errors.append(validation_error(_named(label, "只能使用公开的 http/https 原文或图片地址"), path=path))


# REQ-114：远端只读数据绑定。上限刻意收得比本地 path 紧——远端取数的开销
# （请求、缓存、失败重试）比读内存高一个量级，不该让一张卡片顺手打十几个接口。
MAX_DATABINDING_SELECT_SEGMENTS = 6
MAX_DATABINDING_URL_LEN = 2048


def _check_databinding(
    value: Any, spec: dict[str, Any], path: str, errors: list[dict[str, str]], label: str = ""
) -> None:
    """校验 `databinding`：字面量 | {"path"} 本地绑定 | {"source","select"} 远端只读绑定。

    三态的判据是**键集合精确匹配**，不是"有没有这些键"：`{path, source}` 这种
    半本地半远端的混合形态既说不清该以谁为准，也让前端与校验器各自猜，一律拒。
    """
    if isinstance(value, str):
        limit = int(spec.get("maxLength") or 0)
        if limit and len(value) > limit:
            errors.append(validation_error(_named(label, f"长度不能超过 {limit}"), path=path))
        return

    if isinstance(value, list):
        # DataTable.rows 的字面量形态：照旧走二维表校验。
        _check_rows(value, spec, path, errors, label)
        return

    if isinstance(value, dict):
        keys = set(value)
        if keys == {"path"}:
            binding = value.get("path")
            if isinstance(binding, str) and _POINTER_RE.match(binding):
                return
            errors.append(validation_error(_named(label, "path 必须是以 / 起头的 JSON Pointer"), path=path))
            return
        if keys in ({"source"}, {"source", "select"}):
            source = value.get("source")
            if not isinstance(source, str) or not source:
                errors.append(validation_error(_named(label, "source 必须是非空 http(s) 地址"), path=path))
                return
            if len(source) > MAX_DATABINDING_URL_LEN:
                errors.append(
                    validation_error(_named(label, f"source 不能超过 {MAX_DATABINDING_URL_LEN} 字符"), path=path)
                )
                return
            # 复用既有的公网 URL 闸门：只读数据源必须是公开地址，且不带凭据。
            # 这里挡的是生成期就能判定的形态问题；运行时另有网段黑名单兜底（DNS 解析后判定）。
            _check_url(source, {"maxLength": MAX_DATABINDING_URL_LEN}, f"{path}/source", errors, label)
            if "select" in value:
                select = value.get("select")
                if not isinstance(select, str) or not _POINTER_RE.match(select):
                    errors.append(
                        validation_error(_named(label, "select 必须是以 / 起头的 JSON Pointer"), path=f"{path}/select")
                    )
                elif select.count("/") > MAX_DATABINDING_SELECT_SEGMENTS:
                    errors.append(
                        validation_error(
                            _named(label, f"select 最多 {MAX_DATABINDING_SELECT_SEGMENTS} 层"), path=f"{path}/select"
                        )
                    )
            return
        errors.append(
            validation_error(
                _named(label, "数据绑定只能是 {path} 或 {source, select}"),
                path=path,
            )
        )
        return

    errors.append(
        validation_error(_named(label, "必须是字面量、{path} 或 {source, select} 绑定"), path=path)
    )


def _check_childlist(value: Any, path: str, errors: list[dict[str, str]], label: str = "") -> list[str]:
    """返回该 childlist 引用的组件 id 列表。"""
    if not isinstance(value, list):
        errors.append(validation_error(_named(label, "必须是子组件列表"), path=path))
        return []
    if len(value) > 50:
        errors.append(validation_error(_named(label, "子组件数量不能超过 50"), path=path))
        return []
    refs: list[str] = []
    for index, item in enumerate(value):
        item_path = f"{path}/{index}"
        if isinstance(item, str):
            if not _ID_RE.match(item):
                errors.append(validation_error("子组件 id 不合法", path=item_path))
            else:
                refs.append(item)
            continue
        if not isinstance(item, dict):
            errors.append(validation_error("子项必须是组件 id 或 {id} / {template} 对象", path=item_path))
            continue
        if "id" in item and "template" in item:
            errors.append(validation_error("子项不能同时是静态 id 与 template", path=item_path))
            continue
        if "id" in item:
            target = item.get("id")
            if not isinstance(target, str) or not _ID_RE.match(target):
                errors.append(validation_error("子组件 id 不合法", path=f"{item_path}/id"))
            else:
                refs.append(target)
            continue
        template = item.get("template")
        if not isinstance(template, dict):
            errors.append(validation_error("子项必须是 {id} 或 {template:{componentId,path}}", path=item_path))
            continue
        component_id = template.get("componentId")
        pointer = template.get("path")
        if not isinstance(component_id, str) or not _ID_RE.match(component_id):
            errors.append(validation_error("template.componentId 不合法", path=f"{item_path}/template/componentId"))
        else:
            refs.append(component_id)
        if not isinstance(pointer, str) or not _POINTER_RE.match(pointer):
            errors.append(validation_error("template.path 必须是 JSON Pointer", path=f"{item_path}/template/path"))
    return refs


def _check_rows(value: Any, spec: dict[str, Any], path: str, errors: list[dict[str, str]], label: str = "") -> None:
    """二维字符串表（DataTable 的 rows）：行数、列数、单元格长度三重封顶。

    不强制「一格不少地等于 columns 数」：模型少写一格时前端按 columns 取用、缺列留空，
    比整块界面被拒更划算——契约层只负责形状有界。
    """
    if not isinstance(value, list) or not value:
        errors.append(validation_error(_named(label, "必须是至少一行的二维字符串表"), path=path))
        return
    max_rows = int(spec.get("maxRows") or 0)
    if max_rows and len(value) > max_rows:
        errors.append(validation_error(_named(label, f"最多 {max_rows} 行"), path=path))
        return
    max_columns = int(spec.get("maxColumns") or 0)
    max_length = int(spec.get("maxLength") or 0)
    for row_index, row in enumerate(value):
        row_path = f"{path}/{row_index}"
        if not isinstance(row, list):
            errors.append(validation_error(_named(label, "每一行必须是字符串列表"), path=row_path))
            continue
        if max_columns and len(row) > max_columns:
            errors.append(validation_error(_named(label, f"每行最多 {max_columns} 列"), path=row_path))
            continue
        for cell_index, cell in enumerate(row):
            if not isinstance(cell, str):
                errors.append(validation_error(_named(label, "单元格必须是字符串"), path=f"{row_path}/{cell_index}"))
            elif max_length and len(cell) > max_length:
                errors.append(validation_error(_named(label, f"单元格长度不能超过 {max_length}"), path=f"{row_path}/{cell_index}"))


def _validate_props(
    component: str,
    props: Any,
    path: str,
    errors: list[dict[str, str]],
) -> dict[str, Any]:
    # 通用可选属性（REQ-112 的 visible）对所有组件成立，不写进每个组件的 props；
    # 合并后它既不会触发"不支持属性"，也出现在报错的可用属性候选里。
    spec_props: dict[str, Any] = {**COMPONENTS[component]["props"], **COMMON_PROPS}
    if props is None:
        props = {}
    if not isinstance(props, dict):
        errors.append(validation_error("props 必须是对象", path=path))
        return {}

    normalized: dict[str, Any] = {}
    for key in sorted(set(props) - set(spec_props)):
        errors.append(
            validation_error(
                f"{component} 不支持属性 {key}；可用属性：{', '.join(spec_props) or '（无）'}",
                path=f"{path}/{key}",
            )
        )
    for key, spec in spec_props.items():
        if key not in props:
            if spec.get("required"):
                errors.append(validation_error(f"{component} 缺少必填属性 {key}", path=f"{path}/{key}"))
            continue
        value = props[key]
        item_path = f"{path}/{key}"
        kind = spec.get("type")
        label = f"{component}.{key}"
        if kind == "string":
            _check_string(value, spec, item_path, errors, label)
        elif kind == "url":
            _check_url(value, spec, item_path, errors, label)
        elif kind == "enum":
            _check_enum(value, spec, item_path, errors, label)
        elif kind == "bool":
            if not isinstance(value, bool):
                errors.append(validation_error("必须是布尔值", path=item_path))
        elif kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                errors.append(validation_error("必须是整数", path=item_path))
            else:
                low, high = spec.get("min"), spec.get("max")
                if low is not None and value < low:
                    errors.append(validation_error(f"不能小于 {low}", path=item_path))
                if high is not None and value > high:
                    errors.append(validation_error(f"不能大于 {high}", path=item_path))
        elif kind == "stringlist":
            if not isinstance(value, list):
                errors.append(validation_error("必须是字符串列表", path=item_path))
            else:
                if len(value) > int(spec.get("maxItems") or 0):
                    errors.append(validation_error(f"最多 {spec.get('maxItems')} 项", path=item_path))
                for index, text in enumerate(value):
                    if not isinstance(text, str):
                        errors.append(validation_error("必须是字符串", path=f"{item_path}/{index}"))
                    elif len(text) > int(spec.get("maxLength") or 0):
                        errors.append(validation_error(f"长度不能超过 {spec.get('maxLength')}", path=f"{item_path}/{index}"))
        elif kind == "rows":
            _check_rows(value, spec, item_path, errors, label)
        elif kind == "databinding":
            _check_databinding(value, spec, item_path, errors, label)
        elif kind == "binding":
            limit = int(spec.get("maxLength") or 0)
            if isinstance(value, str):
                # 字面量形态也要受 maxLength 约束：把类型从 string 放宽成 binding 时，
                # 顺手取消上限等于给模型开了一条写长文本的路（Text 原本就限 4000）。
                if limit and len(value) > limit:
                    errors.append(validation_error(f"长度不能超过 {limit}", path=item_path))
            elif isinstance(value, dict) and set(value) == {"path"} and isinstance(value.get("path"), str) and _POINTER_RE.match(value["path"]):
                # 绑定形态的长度由运行时 dataModel 值决定，这里只校验指针形状。
                pass
            else:
                errors.append(validation_error("必须是字符串或 {\"path\": \"/...\"} 绑定", path=item_path))
        elif kind == "boolbinding":
            # 开关型绑定（REQ-112 的 visible）：只认 bool 或 {path}。
            # 刻意不接受 "false" 这类字符串——前端按真值判断，"false" 是 truthy，
            # 会得到一个"看着像关闭、实际仍然显示"的静默错误。
            if isinstance(value, bool):
                pass
            elif isinstance(value, dict) and set(value) == {"path"} and isinstance(value.get("path"), str) and _POINTER_RE.match(value["path"]):
                pass
            else:
                errors.append(validation_error("必须是布尔值或 {\"path\": \"/...\"} 绑定", path=item_path))
        elif kind == "action":
            refs = _validate_action(value, item_path, errors, label)
            if refs:
                value = refs
        elif kind == "childlist":
            _check_childlist(value, item_path, errors, label)
        normalized[key] = value
    _check_cross_props(component, normalized, path, errors)
    return normalized


def _check_cross_props(
    component: str,
    props: dict[str, Any],
    path: str,
    errors: list[dict[str, str]],
) -> None:
    """跨属性一致性：单看每个属性都合法、组合起来却讲不通的情况。

    只放"模型拿到错误信息一轮就能自纠"的判断；结构问题交给组件树校验，
    要读整屏才能判的交给 design-lint。
    """
    # 只有单选才谈得上"点某一项就走"：多选本来就要勾若干个再确认（REQ-104）。
    if component == "ChoiceGroup" and props.get("submit") == "instant" and props.get("mode") == "multi":
        errors.append(
            validation_error(
                _named(f"{component}.submit", "instant 只适用于 mode=single；多选请用默认的显式确认"),
                path=f"{path}/submit",
            )
        )


def _validate_action(value: Any, path: str, errors: list[dict[str, str]], label: str = "") -> dict[str, Any] | None:
    if not isinstance(value, dict):
        errors.append(validation_error(_named(label, "action 必须是对象"), path=path))
        return None
    # L1 本地交互（REQ-106）：kind=local 的动作不提交，只在前端改本地 dataModel。
    # 与提交型共用同一个 action 字段、靠 kind 分流——避免为"不提交的按钮"另造一个组件。
    if value.get("kind") == "local":
        local, local_errors = check_local_action(value, path, label)
        errors.extend(local_errors)
        return local
    kind = value.get("kind")
    if kind is not None and kind != "submit":
        errors.append(
            validation_error(_named(label, "action.kind 只能是 submit 或 local"), path=f"{path}/kind")
        )
    name = value.get("name")
    if not isinstance(name, str) or not ACTION_NAME_RE.match(name):
        errors.append(validation_error(_named(label, "action.name 必填且只能是字母数字与 _ . -"), path=f"{path}/name"))
    # context 走 action.py 的共用上限（与提交期同一套规则）：原先只检查"是对象"，
    # 等于没有上限，模型可借它把任意大内容带进模型上下文（设计文档 §11.2）。
    context, context_errors = check_context(value.get("context", {}), path, label)
    errors.extend(context_errors)
    return {"name": name if isinstance(name, str) else "", "context": context}


def _child_refs(component: str, props: dict[str, Any]) -> list[str]:
    refs: list[str] = []
    for key in COMPONENTS[component]["children"]:
        value = props.get(key)
        if not isinstance(value, list):
            continue
        for item in value:
            if isinstance(item, str):
                refs.append(item)
            elif isinstance(item, dict):
                if isinstance(item.get("id"), str):
                    refs.append(item["id"])
                elif isinstance(item.get("template"), dict) and isinstance(item["template"].get("componentId"), str):
                    refs.append(item["template"]["componentId"])
    return refs


# ── 组件树结构校验 ──────────────────────────────────────────────────────────

def _check_tree(surface: dict[str, Any]) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    components: dict[str, Any] = surface.get("components") or {}
    if "root" not in components:
        errors.append(validation_error("组件树必须包含 id 为 root 的组件", path="/components/root", surface_id=surface.get("surface_id", "")))
        return errors
    # REQ-112：root 是整张界面的入口，允许它按运行时状态消失等于允许"卡片整块空白"——
    # 这种失败模式对用户不可解释（点了一下界面没了），所以在契约层直接拒掉。
    root_props = (components.get("root") or {}).get("props") or {}
    if isinstance(root_props, dict) and "visible" in root_props:
        errors.append(
            validation_error(
                "root 不支持 visible；请把 visible 放到子组件上",
                path="/components/root/props/visible",
                surface_id=surface.get("surface_id", ""),
            )
        )
    if len(components) > LIMITS["max_components_per_surface"]:
        errors.append(
            validation_error(
                f"单个 surface 组件数不能超过 {LIMITS['max_components_per_surface']}",
                surface_id=surface.get("surface_id", ""),
            )
        )
        return errors

    for component_id, definition in components.items():
        for ref in _child_refs(definition["component"], definition["props"]):
            if ref not in components:
                errors.append(
                    validation_error(
                        f"引用了不存在的组件 {ref}",
                        path=f"/components/{component_id}",
                        surface_id=surface.get("surface_id", ""),
                    )
                )
    if errors:
        return errors

    # 从 root 深度优先：检测环与超深
    stack: list[tuple[str, int, tuple[str, ...]]] = [("root", 1, ("root",))]
    seen_depth: dict[str, int] = {}
    while stack:
        component_id, depth, trail = stack.pop()
        if depth > LIMITS["max_depth"]:
            errors.append(
                validation_error(
                    f"组件树深度不能超过 {LIMITS['max_depth']}",
                    path=f"/components/{component_id}",
                    surface_id=surface.get("surface_id", ""),
                )
            )
            return errors
        previous = seen_depth.get(component_id)
        if previous is not None and previous < depth:
            continue
        seen_depth[component_id] = depth
        definition = components.get(component_id)
        if definition is None:
            continue
        for ref in _child_refs(definition["component"], definition["props"]):
            if ref in trail:
                errors.append(
                    validation_error(
                        f"组件树存在环：{' → '.join((*trail, ref))}",
                        path=f"/components/{component_id}",
                        surface_id=surface.get("surface_id", ""),
                    )
                )
                return errors
            stack.append((ref, depth + 1, (*trail, ref)))
    return errors


# ── 数据模型 JSON Pointer ───────────────────────────────────────────────────

def _decode_token(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


def _set_pointer(data: dict[str, Any], pointer: str, value: Any) -> None:
    tokens = [_decode_token(token) for token in pointer.split("/")[1:]]
    cursor = data
    for token in tokens[:-1]:
        nxt = cursor.get(token)
        if not isinstance(nxt, dict):
            nxt = {}
            cursor[token] = nxt
        cursor = nxt
    cursor[tokens[-1]] = value


# ── 主入口 ──────────────────────────────────────────────────────────────────

def _apply_create(surface_id: str, payload: dict[str, Any], path: str, errors: list[dict[str, str]]) -> dict[str, Any] | None:
    if payload.get("surfaceId") != surface_id:
        errors.append(validation_error(f"surfaceId 必须与参数一致（{surface_id}）", path=f"{path}/surfaceId", surface_id=surface_id))
        return None
    if payload.get("catalogId") != CATALOG_ID:
        errors.append(validation_error(f"catalogId 必须是 {CATALOG_ID}", path=f"{path}/catalogId", surface_id=surface_id))
        return None
    send_data_model = payload.get("sendDataModel", False)
    if not isinstance(send_data_model, bool):
        errors.append(validation_error("sendDataModel 必须是布尔值", path=f"{path}/sendDataModel", surface_id=surface_id))
        return None
    if send_data_model:
        errors.append(
            validation_error(
                "sendDataModel=true 属于 L3 持续协作型，本轮未启用",
                path=f"{path}/sendDataModel",
                surface_id=surface_id,
            )
        )
        return None

    theme_id = ""
    theme = payload.get("theme")
    if theme is not None:
        if not isinstance(theme, dict):
            errors.append(validation_error("theme 必须是对象", path=f"{path}/theme", surface_id=surface_id))
            return None
        unknown = sorted(set(theme) - {"themeId"})
        if unknown:
            errors.append(validation_error(f"theme 只接受 themeId，收到：{', '.join(unknown)}", path=f"{path}/theme", surface_id=surface_id))
            return None
        theme_id = str(theme.get("themeId") or "")
        if theme_id not in THEME_PACKS:
            errors.append(
                validation_error(
                    f"themeId 不在主题包白名单内：{' / '.join(THEME_PACKS)}",
                    path=f"{path}/theme/themeId",
                    surface_id=surface_id,
                )
            )
            return None

    unknown = sorted(set(payload) - {"surfaceId", "catalogId", "theme", "sendDataModel"})
    if unknown:
        errors.append(validation_error(f"createSurface 不支持字段：{', '.join(unknown)}", path=path, surface_id=surface_id))
        return None

    return {
        "surface_id": surface_id,
        "catalog_id": CATALOG_ID,
        "theme_id": theme_id,
        "revision": 0,
        "summary": "",
        "title": "",
        "components": {},
        "data_model": {},
    }


def _apply_update_components(surface: dict[str, Any], payload: dict[str, Any], path: str, errors: list[dict[str, str]]) -> None:
    components = payload.get("components")
    if not isinstance(components, list) or not components:
        errors.append(validation_error("components 必须是非空列表", path=f"{path}/components", surface_id=surface["surface_id"]))
        return
    if len(components) > LIMITS["max_components_per_call"]:
        errors.append(
            validation_error(
                f"单次最多更新 {LIMITS['max_components_per_call']} 个组件",
                path=f"{path}/components",
                surface_id=surface["surface_id"],
            )
        )
        return

    merged = dict(surface.get("components") or {})
    seen: set[str] = set()
    for index, raw in enumerate(components):
        item_path = f"{path}/components/{index}"
        if not isinstance(raw, dict):
            errors.append(validation_error("组件必须是对象", path=item_path, surface_id=surface["surface_id"]))
            continue
        unknown = sorted(set(raw) - {"id", "component", "props"})
        if unknown:
            errors.append(validation_error(f"组件不支持字段：{', '.join(unknown)}", path=item_path, surface_id=surface["surface_id"]))
            continue
        component_id = raw.get("id")
        if not isinstance(component_id, str) or not _ID_RE.match(component_id):
            errors.append(validation_error("组件 id 必填，且只能是字母数字与 _ . : -（1-64 字符）", path=f"{item_path}/id", surface_id=surface["surface_id"]))
            continue
        if component_id in seen:
            errors.append(validation_error(f"同一次调用里组件 id 重复：{component_id}", path=f"{item_path}/id", surface_id=surface["surface_id"]))
            continue
        seen.add(component_id)
        component = raw.get("component")
        if not isinstance(component, str) or component not in COMPONENTS:
            errors.append(
                validation_error(
                    f"未知组件 {component!r}；可用组件：{', '.join(COMPONENTS)}",
                    path=f"{item_path}/component",
                    surface_id=surface["surface_id"],
                )
            )
            continue
        props = _validate_props(component, raw.get("props"), f"{item_path}/props", errors)
        merged[component_id] = {"id": component_id, "component": component, "props": props}

    if errors:
        return
    surface["components"] = merged


def _apply_update_data_model(surface: dict[str, Any], payload: dict[str, Any], path: str, errors: list[dict[str, str]]) -> None:
    unknown = sorted(set(payload) - {"surfaceId", "value", "path"})
    if unknown:
        errors.append(validation_error(f"updateDataModel 不支持字段：{', '.join(unknown)}", path=path, surface_id=surface["surface_id"]))
        return
    value = payload.get("value")
    pointer = payload.get("path")
    if pointer is None and value is not None and not isinstance(value, dict):
        errors.append(
            validation_error(
                "整体替换时 value 必须是对象或 null；若要写单个字段请同时给 path",
                path=f"{path}/value",
                surface_id=surface["surface_id"],
            )
        )
        return
    if pointer is not None and (not isinstance(pointer, str) or not _POINTER_RE.match(pointer) or not pointer):
        errors.append(validation_error("path 必须是非空 JSON Pointer", path=f"{path}/path", surface_id=surface["surface_id"]))
        return

    if pointer:
        data_model = copy.deepcopy(surface.get("data_model") or {})
        _set_pointer(data_model, pointer, value)
        surface["data_model"] = data_model
    else:
        surface["data_model"] = {} if value is None else copy.deepcopy(value)

    size = len(json.dumps(surface["data_model"], ensure_ascii=False))
    if size > LIMITS["max_data_model_bytes"]:
        errors.append(
            validation_error(
                f"dataModel 超过 {LIMITS['max_data_model_bytes']} 字节",
                path=f"{path}/value",
                surface_id=surface["surface_id"],
            )
        )


def apply_messages(
    conversation_id: str,
    surface_id: str,
    messages: Any,
    *,
    summary: str = "",
    title: str = "",
    store: SurfaceStore | None = None,
) -> dict[str, Any]:
    """校验并按序应用一次调用里的 A2UI 消息；失败不提交（原子）。"""
    errors: list[dict[str, str]] = []
    if not isinstance(messages, list) or not messages:
        return {
            "ok": False,
            "errors": [validation_error("messages 必须是非空列表", path="/messages")],
        }
    if len(messages) > LIMITS["max_messages_per_call"]:
        return {
            "ok": False,
            "errors": [
                validation_error(f"单次最多 {LIMITS['max_messages_per_call']} 条消息", path="/messages")
            ],
        }
    size = len(json.dumps(messages, ensure_ascii=False))
    if size > LIMITS["max_bytes"]:
        return {
            "ok": False,
            "errors": [validation_error(f"messages 超过 {LIMITS['max_bytes']} 字节", path="/messages")],
        }

    resolved_store = store or SurfaceStore.get()
    current = resolved_store.get_record(conversation_id, surface_id)
    surface: dict[str, Any] = copy.deepcopy(current) if current else {}
    created_here = False
    deleted = False

    for index, raw in enumerate(messages):
        envelope, envelope_errors = validate_envelope(raw, index=index)
        if envelope_errors:
            errors.extend(envelope_errors)
        if envelope is None:
            continue
        kind, payload, path = envelope["kind"], envelope["payload"], envelope["path"]

        if kind == "createSurface":
            if current is not None or created_here:
                errors.append(
                    validation_error(
                        "surface_id 已存在；请改用 updateComponents / updateDataModel 更新，或换一个 id",
                        path=path,
                        surface_id=surface_id,
                    )
                )
                continue
            if resolved_store.count(conversation_id) >= LIMITS["max_surfaces_per_conversation"]:
                errors.append(
                    validation_error(
                        f"同一会话同时活跃的 surface 不能超过 {LIMITS['max_surfaces_per_conversation']} 个",
                        path=path,
                        surface_id=surface_id,
                    )
                )
                continue
            built = _apply_create(surface_id, payload, path, errors)
            if built is not None:
                surface = built
                created_here = True
            continue

        if not surface:
            errors.append(
                validation_error("surface 尚未创建；请先用 createSurface 创建", path=path, surface_id=surface_id)
            )
            continue

        if kind == "updateComponents":
            if payload.get("surfaceId") != surface_id:
                errors.append(validation_error(f"surfaceId 必须与参数一致（{surface_id}）", path=f"{path}/surfaceId", surface_id=surface_id))
                continue
            unknown = sorted(set(payload) - {"surfaceId", "components"})
            if unknown:
                errors.append(validation_error(f"updateComponents 不支持字段：{', '.join(unknown)}", path=path, surface_id=surface_id))
                continue
            _apply_update_components(surface, payload, path, errors)
        elif kind == "updateDataModel":
            if payload.get("surfaceId") != surface_id:
                errors.append(validation_error(f"surfaceId 必须与参数一致（{surface_id}）", path=f"{path}/surfaceId", surface_id=surface_id))
                continue
            _apply_update_data_model(surface, payload, path, errors)
        elif kind == "deleteSurface":
            if payload.get("surfaceId") != surface_id:
                errors.append(validation_error(f"surfaceId 必须与参数一致（{surface_id}）", path=f"{path}/surfaceId", surface_id=surface_id))
                continue
            unknown = sorted(set(payload) - {"surfaceId"})
            if unknown:
                errors.append(validation_error(f"deleteSurface 不支持字段：{', '.join(unknown)}", path=path, surface_id=surface_id))
                continue
            deleted = True

    if errors:
        return {"ok": False, "errors": errors[:20]}

    if deleted:
        resolved_store.delete(conversation_id, surface_id)
        current_revision = (current or {}).get("revision", 0)
        return {
            "ok": True,
            "surface_id": surface_id,
            "revision": current_revision,
            "deleted": True,
            "catalog_id": (current or {}).get("catalog_id", CATALOG_ID),
            "theme_id": (current or {}).get("theme_id", ""),
            "summary": summary,
            "title": (current or {}).get("title", ""),
            "components": [],
            "data_model": {},
            "component_count": 0,
        }

    tree_errors = _check_tree(surface)
    if tree_errors:
        return {"ok": False, "errors": tree_errors[:20]}

    surface["revision"] = int(current.get("revision", 0) if current else 0) + 1
    surface["summary"] = summary
    surface["title"] = title or surface.get("title", "")
    resolved_store.put(conversation_id, surface)
    components = [surface["components"][key] for key in surface["components"]]
    return {
        "ok": True,
        "surface_id": surface_id,
        "revision": surface["revision"],
        "deleted": False,
        "catalog_id": surface["catalog_id"],
        "theme_id": surface["theme_id"],
        "summary": surface["summary"],
        "title": surface["title"],
        "components": components,
        "data_model": surface["data_model"],
        "component_count": len(components),
        "created": created_here,
    }
