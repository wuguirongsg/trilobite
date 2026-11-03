"""``python -m tlb_agent.tui``：解析参数 → 发现运行实例 → 启动终端界面。

用法::

    python -m tlb_agent.tui                # 附着到当前数据根里的运行实例
    python -m tlb_agent.tui --port 57693   # 显式指定 sidecar 端口
    python -m tlb_agent.tui --workspace .  # 工作区根（默认取当前目录）
    python -m tlb_agent.tui --resume       # 载入最近一个 TUI 会话
    python -m tlb_agent.tui --list-sessions
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import __version__
from .instance import InstanceNotFound, default_data_root, discover
from .sessions import SessionError, SessionStore, session_root
from .workspace import resolve_root, workspace_binding


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tlb-tui",
        description="Trilobite 主智能体的终端界面（附着到正在运行的 sidecar）。",
    )
    parser.add_argument("--port", type=int, default=None, help="sidecar 端口（跳过自动发现）")
    parser.add_argument("--data-root", default=None, help="数据根（默认与 sidecar 同解析）")
    parser.add_argument(
        "--workspace",
        default=None,
        help="工作区根：默认取当前目录（在哪个目录启动，那个目录就是这个实例的项目目录）",
    )
    parser.add_argument(
        "--resume",
        nargs="?",
        const="",
        default=None,
        help="载入 TUI 会话：省略 id 取最近一个",
    )
    parser.add_argument("--list-sessions", action="store_true", help="列出本机 TUI 会话后退出")
    parser.add_argument("--print-endpoint", action="store_true", help="只打印发现的实例地址后退出")
    parser.add_argument("--version", action="version", version=f"trilobite-tui {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    data_root = Path(args.data_root) if args.data_root else default_data_root()
    # ``--data-root`` 必须同时决定会话落盘位置，否则 TUI 会一边连 X 的实例、
    # 一边把会话写进默认数据根（``SessionStore`` 的 root 是 sessions 目录本身）。
    store = SessionStore(session_root(data_root))
    # 工作区 = 启动目录（启动器会显式传 ``--workspace``；直接跑 -m 时退回 cwd）。
    binding = workspace_binding(resolve_root(args.workspace), data_root)

    if args.list_sessions:
        metas = store.list()
        if not metas:
            print(f"（{store.root} 下还没有会话）")
            return 0
        for meta in metas:
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(meta.updated_at or meta.created_at))
            print(f"{meta.id}  {stamp}  {meta.message_count:>4} 条  {meta.title or '（未命名）'}")
        return 0

    try:
        instance = discover(port=args.port, data_root=data_root)
    except InstanceNotFound as exc:
        print(f"[tlb-tui] {exc}", file=sys.stderr)
        return 2

    if args.print_endpoint:
        print(instance.describe())
        return 0

    session = None
    if args.resume is not None:
        try:
            session = store.load(args.resume) if args.resume else store.latest()
        except SessionError as exc:
            print(f"[tlb-tui] {exc}", file=sys.stderr)
            return 2
        if session is None:
            print("[tlb-tui] 没有可载入的会话，改为新建。", file=sys.stderr)

    from .app import TrilobiteTui  # 延迟导入：--help / 发现失败时不需要 textual

    app = TrilobiteTui(instance, store=store, session=session, workspace=binding)
    app.run()
    return 0


if __name__ == "__main__":  # pragma: no cover - 入口
    raise SystemExit(main())
