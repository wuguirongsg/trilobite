"""L2 提交型交互的动作域：有界校验与幂等键。

**为什么单独成模块**：这套边界被两处使用——生成期（`validator.py` 校验模型写进
`Button.action` 的内容）与提交期（handler 校验前端提交的 `ui_action`）。两处必须共用
同一套上限，否则会出现"生成时放行、提交时拒绝"这类很难查的行为不一致。

**依赖方向**：只依赖标准库与 `envelope`（后者也只依赖 `catalog`，都无重依赖）。
不要 import 包内其他模块（`validator.py` 要 import 本文件，反向成环），也不要 import
`core`——`a2ui/__init__.py` 会连带导入 langchain 与工具模块，`core/models.py` 若反向
依赖 a2ui 会成环（2026-10-02 读代码确认）。

**为什么要有上限**：在本次改动前，校验器只检查 `context` 是对象、**没有任何上限**，
模型可以借它把任意大的内容带进模型上下文，属成本与安全双重缺口（设计文档 §11.2）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from tlb_agent.a2ui.envelope import validation_error

# 与 catalog 中 Button.action 的 name 规则一致；生成期与提交期共用同一个常量。
ACTION_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

# 设计文档 §11.2 冻结的上限：context 是"用户在界面上提交了什么"的摘要，
# 不是数据搬运通道。取"够用且远小于一次工具输出"的量级。
MAX_CONTEXT_KEYS = 20
MAX_CONTEXT_KEY_LEN = 40
MAX_CONTEXT_VALUE_LEN = 200
MAX_CONTEXT_LIST_ITEMS = 20
MAX_CONTEXT_BYTES = 2048

# 幂等键 = surfaceId:componentId:revision:actionName，**确定性、不含随机量**。
# 含随机 nonce 会让两次双击得到两个不同的键，"只执行一次"必然失效（设计文档 §11.1③）。
# 键只做整体比较、不解析，因此 id 里理论上出现 ":" 不会造成歧义。
MAX_IDEMPOTENCY_KEY_LEN = 200
MAX_ID_LEN = 64

_INVALID: Any = object()


def _err(message: str, path: str = "", label: str = "") -> dict[str, str]:
    text = f"{label}：{message}" if label else message
    return validation_error(text, path=path)


def build_idempotency_key(surface_id: str, component_id: str, revision: int, action_name: str) -> str:
    """确定性幂等键。前端与 sidecar 必须算出同一个值（不一致会被拒，见 parse_ui_action）。"""
    return f"{surface_id}:{component_id}:{int(revision)}:{action_name}"


def _checked_value(value: Any, path: str, errors: list[dict[str, str]], label: str) -> Any:
    """只放行标量与字符串数组：context 是摘要，嵌套结构说明用错了地方。"""
    if isinstance(value, str):
        if len(value) > MAX_CONTEXT_VALUE_LEN:
            errors.append(_err(f"字段值不能超过 {MAX_CONTEXT_VALUE_LEN} 字符", path, label))
            return _INVALID
        return value
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return value
    if isinstance(value, list):
        if len(value) > MAX_CONTEXT_LIST_ITEMS:
            errors.append(_err(f"字段数组最多 {MAX_CONTEXT_LIST_ITEMS} 项", path, label))
            return _INVALID
        for index, item in enumerate(value):
            if not isinstance(item, str):
                errors.append(_err("数组元素只能是字符串", f"{path}/{index}", label))
                return _INVALID
            if len(item) > MAX_CONTEXT_VALUE_LEN:
                errors.append(_err(f"数组元素不能超过 {MAX_CONTEXT_VALUE_LEN} 字符", f"{path}/{index}", label))
                return _INVALID
        return value
    errors.append(_err("字段值只能是字符串 / 数字 / 布尔 / 字符串数组", path, label))
    return _INVALID


def check_context(context: Any, path: str = "", label: str = "") -> tuple[dict[str, Any], list[dict[str, str]]]:
    """校验并归一化 `action.context`，返回 (归一化结果, 错误列表)。

    不提前返回：一次把所有越界字段都报出来，模型一轮就能改完。
    """
    prefix = f"{path}/context" if path else "context"
    if not isinstance(context, dict):
        return {}, [_err("action.context 必须是对象", prefix, label)]

    errors: list[dict[str, str]] = []
    if len(context) > MAX_CONTEXT_KEYS:
        errors.append(_err(f"action.context 最多 {MAX_CONTEXT_KEYS} 个字段，当前 {len(context)} 个", prefix, label))

    normalized: dict[str, Any] = {}
    for key, value in context.items():
        item_path = f"{prefix}/{key}"
        if not isinstance(key, str) or not key.strip():
            errors.append(_err("action.context 的字段名不能为空", item_path, label))
            continue
        if len(key) > MAX_CONTEXT_KEY_LEN:
            errors.append(_err(f"action.context 字段名不能超过 {MAX_CONTEXT_KEY_LEN} 字符", item_path, label))
            continue
        checked = _checked_value(value, item_path, errors, label)
        if checked is not _INVALID:
            normalized[key] = checked

    if not errors:
        encoded = json.dumps(normalized, ensure_ascii=False).encode("utf-8")
        if len(encoded) > MAX_CONTEXT_BYTES:
            errors.append(_err(f"action.context 序列化后不能超过 {MAX_CONTEXT_BYTES} 字节", prefix, label))
    return normalized, errors


@dataclass(frozen=True)
class UiAction:
    """前端提交上来的结构化动作（提交期）。

    与生成期的 `Button.action`（只有 name + context）有意分开：提交还必须说明
    "在哪个界面的哪个组件上、针对哪个 revision"，否则无从做 revision 门控与审计。
    """

    surface_id: str
    component_id: str
    revision: int
    name: str
    context: dict[str, Any] = field(default_factory=dict)
    idempotency_key: str = ""


def parse_ui_action(raw: Any) -> tuple[UiAction | None, list[dict[str, str]]]:
    """解析并校验 `ChatRequest.ui_action`。返回 (动作, 错误列表)；有错时动作为 None。

    id 只做长度与空值检查：真实性与"界面是否还存在"由 handler 拿 store 核对
    （比字符集检查更强），这里不重复一遍字符集规则。
    """
    path = "ui_action"
    if not isinstance(raw, dict):
        return None, [_err("ui_action 必须是对象", path)]

    errors: list[dict[str, str]] = []

    def _checked_id(value: Any, key: str) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_ID_LEN:
            errors.append(_err(f"{path}.{key} 必须是 1~{MAX_ID_LEN} 字符的 id", f"{path}/{key}"))
            return ""
        return value

    surface_id = _checked_id(raw.get("surfaceId"), "surfaceId")
    component_id = _checked_id(raw.get("componentId"), "componentId")

    raw_revision = raw.get("revision")
    revision = -1
    if isinstance(raw_revision, bool) or not isinstance(raw_revision, int) or raw_revision < 0:
        errors.append(_err("ui_action.revision 必须是非负整数", f"{path}/revision"))
    else:
        revision = raw_revision

    action_raw = raw.get("action", {})
    name = ""
    context: dict[str, Any] = {}
    if not isinstance(action_raw, dict):
        errors.append(_err("ui_action.action 必须是对象", f"{path}/action"))
    else:
        raw_name = action_raw.get("name")
        if not isinstance(raw_name, str) or not ACTION_NAME_RE.match(raw_name):
            errors.append(_err("ui_action.action.name 必填且只能是字母数字与 _ . -", f"{path}/action/name"))
        else:
            name = raw_name
        context, context_errors = check_context(action_raw.get("context", {}), f"{path}/action")
        errors.extend(context_errors)

    key = raw.get("idempotencyKey")
    if not isinstance(key, str) or not key.strip() or len(key) > MAX_IDEMPOTENCY_KEY_LEN:
        errors.append(_err(f"ui_action.idempotencyKey 必填且不超过 {MAX_IDEMPOTENCY_KEY_LEN} 字符", f"{path}/idempotencyKey"))
    elif surface_id and component_id and revision >= 0 and name:
        expected = build_idempotency_key(surface_id, component_id, revision, name)
        if key != expected:
            errors.append(
                _err(
                    "ui_action.idempotencyKey 与提交内容不一致（应为 surfaceId:componentId:revision:actionName）",
                    f"{path}/idempotencyKey",
                )
            )

    if errors:
        return None, errors
    return (
        UiAction(
            surface_id=surface_id,
            component_id=component_id,
            revision=revision,
            name=name,
            context=context,
            idempotency_key=key,
        ),
        [],
    )



# ── 投影：模型上下文里看到的「界面提交」长什么样 ─────────────────────────────
#
# 这里是**唯一**的投影入口：客户端正文只负责展示，模型读到的一律由结构化字段派生。
# 否则客户端文本就成了提示注入通道（模型自己生成的 surface 内容也会经它回流）。

def _render_value(value: Any) -> str:
    if isinstance(value, list):
        return "/".join(str(item) for item in value)
    return str(value)


def project_ui_action(action: UiAction) -> str:
    """把结构化提交渲染成模型上下文里的**一行**有界摘要。

    刻意不放 surface 标题：surfaceId 足以让模型对上它自己之前那次 render_ui
    （标题就在那段历史里）；而标题要么来自客户端（不可信），要么需要查库
    （投影点在历史渲染时拿不到会话上下文）。
    """
    fields = "、".join(f"{key}={_render_value(value)}" for key, value in action.context.items())
    return (
        "【界面提交】用户按下了界面上的动作按钮，这是一次**结构化提交**而不是自由文本："
        f"surface={action.surface_id}、组件={action.component_id}、动作={action.name}、"
        f"字段：{fields or '无附加字段'}；界面修订 {action.revision}。"
        "它代表本回合的用户意图。"
    )


def project_ui_action_payload(payload: Any) -> str:
    """投影点的兜底入口：载荷可解析就渲染细节，不可解析也不能抛异常。

    历史消息里可能留着旧版本写入的载荷，渲染历史不能因为一条坏数据整轮失败。
    """
    action, _errors = parse_ui_action(payload)
    if action is None:
        return (
            "【界面提交】用户提交了一次界面操作，但结构化内容无法解析（可能来自旧版本）。"
            "如需处理，请先请用户重新提交一次。"
        )
    return project_ui_action(action)
