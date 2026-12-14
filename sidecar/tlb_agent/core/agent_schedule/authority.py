"""日程的授权范围：把 ``manage_schedule`` 声明的 autonomy 变成审批能看见的事实。

背景：``autonomy`` 以前只有 ``build_prompt`` 读，审批链完全不看它——用户把日程
改成 auto 档，执行结果一个字都不会变。这个模块补的就是这条断线。

但档位本身不能当授权凭据：日程是模型调 ``manage_schedule`` 写的，如果
``autonomy == auto`` 就等于「免审」，模型给自己写一个 auto 就把授权边界改掉
了。所以这里刻意把权限收得很窄：

1. 只认固定在 ``KNOWN_ACTIONS`` 里的动作类型。模型在 ``allowed_actions`` 里写
   别的字符串（"publish"、"order.submit"）不会生效，凭空变不出权限；
2. 只有 ``autonomy == auto`` 才进入这条通道；``ask`` / ``notify_only`` 一律返回
   空，与改动前完全一致；
3. 即便动作类型被授权，放不放行还要过 ``approval_rules.recoverable_intent``：
   拿不到目标文字、或者目标像「发布 / 群发 / 下单 / 支付 / 删除」的，仍然走原来
   的审批路径；
4. 非日程会话（``session_id`` 没有 ``companion:schedule:`` 前缀）根本不进来。

换句话说：这条通道只解释「用户已经授权的日程，做什么动作时不必再逐个问」，
它不扩大任何不可逆副作用的边界。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

#: 日程会话 id 的固定前缀，由 ``agent_schedule.runtime`` 拼接。
SESSION_PREFIX = "companion:schedule:"

AUTONOMY_AUTO = "auto"

#: 这条通道认的动作类型。不在表内的字符串一律无效——模型自造名字不会生效。
KNOWN_ACTIONS = frozenset({"browser.click", "browser.type"})

#: 日程声明了 auto 但没列 ``allowed_actions`` 时给什么：只给可撤回的那两类。
DEFAULT_ACTIONS: tuple[str, ...] = ("browser.click", "browser.type")

#: 授权范围的缓存时间。日程改档后最多这么久生效，避免每次工具调用都查库。
CACHE_TTL_SECONDS = 60.0


@dataclass(frozen=True)
class Scope:
    """一条日程声明的授权范围。"""

    schedule_id: str
    autonomy: str
    actions: tuple[str, ...]

    def allows(self, action: str) -> bool:
        return action in KNOWN_ACTIONS and action in self.actions


def action_for(tool_name: str, args: dict | None) -> str:
    """把一次工具调用映射成动作类型；映射不出来返回空串。"""
    if tool_name != "browser_act":
        return ""
    action = str((args or {}).get("action") or "").strip().lower()
    if action in {"click", "type"}:
        return f"browser.{action}"
    return ""


def _resolve(schedule_id: str) -> Scope | None:
    try:
        from tlb_agent.core.agent_schedule.store import get_schedule_store

        schedule = get_schedule_store().get(schedule_id)
    except Exception:
        # 查不到就当没有授权：宁可多问一次，也不能因为数据库抖动而放开。
        return None
    if not isinstance(schedule, dict):
        return None
    autonomy = str(schedule.get("autonomy") or "").strip()
    if autonomy != AUTONOMY_AUTO:
        return None
    raw = schedule.get("allowed_actions")
    declared = [str(item).strip() for item in raw] if isinstance(raw, list) else []
    declared = [item for item in declared if item in KNOWN_ACTIONS]
    if declared:
        actions = tuple(declared)
    elif raw:
        # 声明了动作但一个都不在白名单里：按写错处理，不给默认权限。
        # 否则「写个垃圾名字」反而换来一份默认授权，等于奖励含糊。
        actions = ()
    else:
        actions = DEFAULT_ACTIONS
    return Scope(schedule_id=schedule_id, autonomy=autonomy, actions=actions)


_cache: dict[str, tuple[float, Scope | None]] = {}


def scope_for_session(session_id: str) -> Scope | None:
    """按会话 id 取日程授权范围；不是日程会话就返回 None。"""
    sid = str(session_id or "").strip()
    if not sid.startswith(SESSION_PREFIX):
        return None
    now = time.monotonic()
    hit = _cache.get(sid)
    if hit is not None and now - hit[0] <= CACHE_TTL_SECONDS:
        return hit[1]
    scope = _resolve(sid[len(SESSION_PREFIX):])
    _cache[sid] = (now, scope)
    return scope


def reset_cache() -> None:
    """清空缓存（测试与改档后立即生效用）。"""
    _cache.clear()
