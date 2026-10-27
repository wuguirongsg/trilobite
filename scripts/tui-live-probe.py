#!/usr/bin/env python3
"""真机探针：用一个真实运行实例跑一轮对话，验证 TUI 走的协议面。

它复用 ``tlb_agent.tui`` 的实例发现与客户端（不是另写一套探测逻辑），因此通过即代表
TUI 侧「发现 → 建 run → 消费事件 → 审批 → 取消」这条路是通的；它不启动 textual 界面。

用法::

    python scripts/tui-live-probe.py --message "请只回复两个字符：OK"
    python scripts/tui-live-probe.py --message "..." --auto-approve allow
    python scripts/tui-live-probe.py --message "..." --cancel-after 2

退出码：0 = 拿到 done；1 = 失败/超时；2 = 找不到实例。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "sidecar"
if str(SIDECAR) not in sys.path:
    sys.path.insert(0, str(SIDECAR))

from tlb_agent.tui.client import ServerError, TuiClient, tool_output_text  # noqa: E402
from tlb_agent.tui.instance import InstanceNotFound, discover  # noqa: E402


async def run(args: argparse.Namespace) -> int:
    try:
        instance = discover(port=args.port)
    except InstanceNotFound as exc:
        print(f"[probe] {exc}", file=sys.stderr)
        return 2

    print(f"[probe] 实例 {instance.describe()}")
    conversation_id = args.conversation or f"tui-probe-{uuid.uuid4().hex[:8]}"
    print(f"[probe] conversation_id={conversation_id}")
    messages = [{"role": "user", "content": args.message}]

    counts: dict[str, int] = {}
    assistant: list[str] = []
    tool_names: list[str] = []
    auth_results: list[str] = []

    async with TuiClient(instance.base_url) as client:
        started = await client.start_run(messages, conversation_id=conversation_id)
        run = started.get("run") or {}
        run_id = str(run.get("run_id") or "")
        if not run_id:
            print(f"[probe] 服务端没有返回 run：{started}", file=sys.stderr)
            return 1
        print(f"[probe] run_id={run_id} status={started.get('status')}")

        cancel_task: asyncio.Task | None = None
        seen_events = 0

        async def _maybe_cancel() -> None:
            await asyncio.sleep(args.cancel_after)
            print("[probe] 发出取消")
            try:
                print(f"[probe] cancel → {await client.cancel(run_id)}")
            except ServerError as exc:
                print(f"[probe] cancel 失败：{exc}", file=sys.stderr)

        try:
            async with asyncio.timeout(args.timeout):
                async for event in client.events(run_id):
                    seen_events += 1
                    event_type = str(event.get("type") or "")
                    counts[event_type] = counts.get(event_type, 0) + 1
                    if args.verbose:
                        print(f"[event] {event_type} {json.dumps(event, ensure_ascii=False)[:200]}")
                    if event_type == "token":
                        assistant.append(str(event.get("content") or ""))
                    elif event_type == "tool_start":
                        tool_names.append(str(event.get("name") or ""))
                        print(f"[probe] 工具开始：{event.get('name')} {json.dumps(event.get('input') or {}, ensure_ascii=False)[:160]}")
                    elif event_type == "tool_end":
                        print(f"[probe] 工具结束：{event.get('name')} {tool_output_text(event.get('output'))[:160]!r}")
                    elif event_type == "auth_required":
                        decision = args.auto_approve
                        if decision == "none":
                            print(f"[probe] 需要审批但探针不自动应答：{event.get('name')}")
                            auth_results.append("pending")
                            continue
                        approved = decision == "allow"
                        print(f"[probe] 审批 {event.get('name')} → {decision}")
                        print(f"[probe] decision → {await client.decide_auth(str(event.get('request_id')), approved)}")
                        auth_results.append(decision)
                    if args.cancel_after and cancel_task is None:
                        cancel_task = asyncio.create_task(_maybe_cancel())
                    if event_type == "done":
                        break
        except TimeoutError:
            print(f"[probe] 超时（{args.timeout}s）", file=sys.stderr)
            return 1
        finally:
            if cancel_task is not None:
                cancel_task.cancel()
            record = await client.get_run(run_id)

    text = "".join(assistant).strip()
    print(f"[probe] 事件统计：{counts}")
    print(f"[probe] run 终态：{record.get('status')}")
    if tool_names:
        print(f"[probe] 工具调用：{tool_names}")
    if auth_results:
        print(f"[probe] 审批结果：{auth_results}")
    print(f"[probe] 正文（{len(text)} 字符）：\n{text[:800]}")
    return 0 if record.get("status") in {"completed", "cancelled"} else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="TUI 协议真机探针")
    parser.add_argument("--message", required=True, help="这一轮发给主智能体的话")
    parser.add_argument("--port", type=int, default=None, help="sidecar 端口（跳过自动发现）")
    parser.add_argument("--conversation", default="", help="复用某个 conversation_id")
    parser.add_argument(
        "--auto-approve",
        choices=["allow", "deny", "none"],
        default="none",
        help="审批事件怎么应答（none = 只记录不答）",
    )
    parser.add_argument("--cancel-after", type=float, default=0.0, help="N 秒后取消（0 不取消）")
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
