"""Run the exact chat prefetch adapter against a real, explicitly supplied root."""
import argparse
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sidecar"))
from tlb_agent.core import workspace_context
from tlb_agent.core.snn_prefetch import prefetch
from tlb_agent.tools.files import list_dir, read_file, search_files


async def run(args):
    tools = {t.name: t for t in [list_dir, read_file, search_files]}
    token = workspace_context.set_run_workspace(root=args.workspace, project_id="snn-local", bound=True)
    events = []
    try:
        async def invoke(fn, params):
            return await fn.ainvoke(params)
        async for event in prefetch(task=args.task, root=args.workspace, tools=tools,
                worker=str(args.worker), checkpoint=str(args.checkpoint), invoke=invoke):
            events.append(event)
            if event["type"] != "__snn_record__":
                summary = dict(event)
                if "output" in summary:
                    summary["output"] = summary["output"][:180] + "…"
                print(json.dumps(summary, ensure_ascii=False), flush=True)
    finally:
        workspace_context.reset_run_workspace(token)
    if args.output:
        args.output.write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ["workspace", "worker", "checkpoint"]:
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if any(not p.is_absolute() for p in [args.workspace, args.worker, args.checkpoint]):
        parser.error("workspace/worker/checkpoint require absolute paths")
    asyncio.run(run(args))
