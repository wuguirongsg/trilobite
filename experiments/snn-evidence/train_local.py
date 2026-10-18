"""Build an explicit experimental tool-adapter model using real temporary files.

Teacher labels are fixture instructions, not LLM demonstrations. Run with the
sidecar Python environment; never trains on or writes into a user's project.
"""
import argparse
import asyncio
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sidecar"))
from tlb_agent.core import workspace_context
from tlb_agent.core.snn_prefetch import Candidates, VERSION
from tlb_agent.tools.files import list_dir, read_file, search_files


async def collect(root, task, instructions):
    tools = {t.name: t for t in [list_dir, search_files, read_file]}
    state = Candidates(task, root, set(tools))
    steps = []
    for index, (name, value) in enumerate(instructions):
        observation = state.observe(6 - index)
        if name in {"ready", "defer"}:
            identity = name
        else:
            identity = next(i for i, a in state.actions.items() if a["name"] == name and (
                a["args"].get("path") == value if name == "read_file" else a["args"].get("query") == rf"\b{re.escape(value)}\b"))
        steps.append([observation, identity])
        if name not in {"ready", "defer"}:
            action = state.actions[identity]
            output = str(await tools[name].ainvoke(action["args"]))
            state.result(identity, output)
    return {"steps": steps}


async def demonstrations():
    with tempfile.TemporaryDirectory(prefix="snn-real-training-") as folder:
        root = Path(folder)
        token = workspace_context.set_run_workspace(root=root, project_id="snn-fixture", bound=True)
        try:
            files = ["README.md", "GUIDE.md", "project.json", "config.toml", "src/main.py", "docs/usage.md"]
            symbols = ["load_profile", "parse_settings", "start_server", "read_config", "create_app", "run_worker"]
            for index, (file, symbol) in enumerate(zip(files, symbols)):
                path = root / file
                path.parent.mkdir(parents=True, exist_ok=True)
                body = f"# Example project {index}\ndef {symbol}():\n    return 'configuration ready'\n"
                if index % 2:
                    body += "\n项目说明与配置要求，这是较长的中文资料。 configuration documentation example\n" * 60
                path.write_text(body, encoding="utf-8")
            # Multiple real hits teach source selection, rather than merely
            # opening the only result returned by an unrealistically easy search.
            (root / "references.py").write_text("\n".join(f"from sources import {s}" for s in symbols), encoding="utf-8")
            (root / "calls.py").write_text("\n".join(f"result = {s}()" for s in symbols), encoding="utf-8")
            demos = []
            for index, (file, symbol) in enumerate(zip(files, symbols)):
                for prefix in ["先读取", "看看", "分析文件", "帮我检查"]:
                    demos.append(await collect(root, f"{prefix} {file}", [("read_file", file), ("ready", "")]))
                for prefix in ["检查", "分析", "帮我查一下", "定位"]:
                    demos.append(await collect(root, f"{prefix} {symbol}", [("search_files", symbol), ("read_file", file), ("ready", "")]))
            for task in ["你好", "先别读取项目", "等我补充一下", "暂时不用操作"]:
                demos.append(await collect(root, task, [("defer", "")]))
            return demos
        finally:
            workspace_context.reset_run_workspace(token)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binaries", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=8)
    args = parser.parse_args()
    if not args.output.is_absolute() or not args.binaries.is_absolute():
        parser.error("paths must be absolute")
    args.output.mkdir(parents=True, exist_ok=True)
    initial, model = args.output / "initial.json", args.output / "policy.json"
    demos = asyncio.run(demonstrations())
    # Repetition is training, not additional independent examples.
    corpus = args.output / "demonstrations.json"
    corpus.write_text(json.dumps(demos * args.epochs, ensure_ascii=False), encoding="utf-8")
    subprocess.run([str(args.binaries / "init"), str(initial)], check=True)
    subprocess.run([str(args.binaries / "train"), str(initial), str(corpus), str(model)], check=True)
    manifest = {"adapter": VERSION, "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
                "teacher": "fixture_instructions_not_llm", "unique_trajectories": len(demos),
                "epochs": args.epochs, "status": "experimental_not_promoted"}
    model.with_suffix(".prefetch.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(model)


if __name__ == "__main__":
    main()
