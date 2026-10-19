"""Opt-in Rust SNN tool decisions before the first model request.

The policy chooses among bounded read-only candidates. This module does not decide
which candidate is correct, call an LLM, or promote/update models during chat.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

VERSION = "snn-prefetch-v3"
TOOLS = frozenset({"list_dir", "search_files", "read_file"})
MAX_OUTPUT = 16_000
MAX_AUTONOMOUS_CALLS = 2
CONTEXT_BYTES = 4096


def workspace_key(root: Path) -> str:
    return hashlib.sha256(str(root.resolve()).encode()).hexdigest()


def task_key(task: str) -> str:
    return hashlib.sha256(task.strip().encode()).hexdigest()


def execution_context_allowed(req) -> bool:
    history = req.messages[next((i for i, m in enumerate(req.messages) if m.role == "user"), len(req.messages)):]
    if len(history) != 1 or req.chapter_id:
        return False
    if any(m.attachments or m.mentions or m.ui_action for m in history):
        return False
    # Ordinary project identity is already bound by the authoritative root.
    # Focused materials/tasks and unknown extra context need the LLM first.
    identity = {"project_title", "workspace_path", "workspace_type"}
    return not any(value for key, value in req.context_scope.items() if key not in identity)


def execution_prefix(model: dict, task: str, root: Path) -> list[dict]:
    """Temporary admission boundary, not a claim of semantic generalization."""
    for item in model.get("execution_prefixes", []):
        if (item.get("scope") == workspace_key(root) and item.get("task") == task_key(task)
                and item.get("review_version") == "snn-teacher-review-v1"):
            raw = item.get("actions", [])
            if not isinstance(raw, list) or not 1 <= len(raw) <= 5:
                continue
            actions = [canonical_action(root, a.get("name"), a.get("args")) for a in raw if isinstance(a, dict)]
            if len(actions) == len(raw) and all(actions):
                return actions
    return []


def context_records(records: list[dict]) -> list[dict]:
    """Keep the audit intact; only bounded excerpts enter the model prompt."""
    remaining = CONTEXT_BYTES
    result = []
    marker = "\n[SNN excerpt only; full result retained in tool audit. Read the file if more evidence is needed.]"
    for record in records[:MAX_AUTONOMOUS_CALLS]:
        if remaining <= len(marker.encode()):
            break
        limit = min(2048, remaining)
        raw = str(record["output"]).encode()
        excerpt = raw[:limit - len(marker.encode())].decode("utf-8", errors="ignore") + marker
        remaining -= len(excerpt.encode())
        result.append({**record, "output": excerpt})
    return result


def bounded_output(output: str) -> str:
    encoded = str(output).encode("utf-8")
    if len(encoded) <= MAX_OUTPUT:
        return str(output)
    marker = "\n[SNN evidence output truncated]"
    return encoded[:MAX_OUTPUT - len(marker)].decode("utf-8", errors="ignore") + marker


def canonical_action(root: Path, name: str, args: dict) -> dict | None:
    """Validate a bounded, project-local read action; never accept model code."""
    if name not in TOOLS or not isinstance(args, dict):
        return None
    fields = {"list_dir": {"path"}, "read_file": {"path", "offset", "limit", "unit", "outline_only", "char_offset", "encoding"},
              "search_files": {"query", "folder", "glob", "limit", "regex", "case_sensitive", "encoding"}}
    if set(args) - fields[name] or args.get("encoding", "auto") != "auto":
        return None
    key = "folder" if name == "search_files" else "path"
    path = args.get(key, "")
    if not isinstance(path, str) or len(path) > 1000:
        return None
    try:
        path = (root / path).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return None
    path = "" if path == "." else path
    normalized = {key: path}
    if name == "list_dir":
        return {"name": name, "args": normalized}
    limit = args.get("limit", 200 if name == "read_file" else 50)
    if type(limit) is not int or not 1 <= limit <= 200:
        return None
    normalized["limit"] = limit
    if name == "read_file":
        offset = args.get("offset", 1)
        if (not path or type(offset) is not int or not 0 <= offset <= 1_000_000
                or args.get("unit", "line") != "line" or args.get("outline_only", False) is not False
                or args.get("char_offset", 0) != 0):
            return None
        normalized["offset"] = max(1, offset)
    else:
        query, glob = args.get("query"), args.get("glob", "")
        if not isinstance(query, str) or not query.strip() or len(query) > 300 or not isinstance(glob, str) or len(glob) > 300:
            return None
        normalized.update(query=query, glob=glob)
        for flag in ("regex", "case_sensitive"):
            if type(args.get(flag, False)) is not bool:
                return None
            normalized[flag] = args.get(flag, False)
    return {"name": name, "args": normalized}


def learned_actions(model: dict, root: Path) -> list[dict]:
    scope = workspace_key(root)
    actions = []
    for item in model.get("candidate_actions", [])[:256]:
        if item.get("scope") == scope:
            raw = item.get("action", {})
            action = canonical_action(root, raw.get("name"), raw.get("args"))
            if action is not None and action not in actions:
                actions.append(action)
    return actions


@dataclass(frozen=True)
class RuntimeConfig:
    worker: str
    checkpoint: str


def runtime_config(settings) -> RuntimeConfig | None:
    """Explicit env wins; a source-only local opt-in survives desktop restarts."""
    if getattr(settings, "tlb_snn_enabled", False):
        return RuntimeConfig(settings.tlb_snn_worker, settings.tlb_snn_checkpoint)
    if "tlb_snn_enabled" in getattr(settings, "model_fields_set", set()):
        return None
    if getattr(settings, "tlb_runtime_mode", "") != "source":
        return None
    root = Path(getattr(settings, "tlb_source_root", ""))
    if not root.is_absolute():
        return None
    path = root / ".build" / "snn-prefetch" / "runtime.json"
    try:
        if path.stat().st_size > 4096:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("enabled") is not True:
            return None
        worker, checkpoint = data["worker"], data["checkpoint"]
        if not isinstance(worker, str) or not isinstance(checkpoint, str):
            return None
        if not Path(worker).is_absolute() or not Path(checkpoint).is_absolute():
            return None
        return RuntimeConfig(worker, checkpoint)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def runtime_status(settings) -> dict:
    """Expose readiness booleans only, never credentials or physical paths."""
    config = runtime_config(settings)
    if config is None:
        return {"enabled": False, "ready": False}
    try:
        model = Path(config.checkpoint)
        manifest = json.loads(model.with_suffix(".prefetch.json").read_text(encoding="utf-8"))
        ready = (isinstance(manifest, dict) and Path(config.worker).is_file()
                 and os.access(config.worker, os.X_OK) and manifest.get("adapter") == VERSION
                 and manifest.get("sha256") == hashlib.sha256(model.read_bytes()).hexdigest())
    except (OSError, ValueError, TypeError):
        ready = False
    return {"enabled": True, "ready": ready, "adapter": VERSION}


def lexical(text: str) -> str:
    """Frozen local encoding: ASCII words + Chinese character uni/bigrams."""
    parts = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|[\u3400-\u9fff]+", text[:MAX_OUTPUT])
    tokens = []
    for part in parts:
        if part.isascii():
            tokens.append(part)
        else:
            tokens.extend(part)
            tokens.extend(part[i:i + 2] for i in range(len(part) - 1))
    # A long file must not overwhelm the small rate-coded network with thousands
    # of repeated character features. Evidence delivered to the analyst is intact.
    return " ".join(list(dict.fromkeys(tokens))[:64])


class Candidates:
    def __init__(self, task: str, root: Path, available: set[str], learned=()):
        self.task = task
        self.root = root.resolve()
        self.available = TOOLS & available
        self.actions: dict[str, dict] = {}
        self.descriptions: dict[str, str] = {}
        self.evidence = ""
        self.feedback = "initial observation"
        self.used: set[str] = set()
        self.add("list_dir", {"path": ""}, "project directory")
        # Syntax-only extraction generates options; it does not select a tool.
        queries = list(dict.fromkeys(re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", task)))[:6]
        for query in queries:
            self.add("search_files", {"query": rf"\b{re.escape(query)}\b", "regex": True, "limit": 12}, query)
        for path in re.findall(r"[A-Za-z0-9_./-]+\.(?:md|toml|json|py|rs|ts|tsx|yaml|yml)\b", task):
            self.file(path)
        for raw in learned:
            action = canonical_action(self.root, raw.get("name"), raw.get("args"))
            if action:
                self.add(action["name"], action["args"], json.dumps(action["args"], ensure_ascii=False))

    def local(self, path: str) -> bool:
        try:
            (self.root / path).resolve().relative_to(self.root)
            return not Path(path).is_absolute()
        except (ValueError, OSError):
            return False

    def add(self, name: str, args: dict, description: str):
        if name not in self.available or len(self.actions) >= 32:
            return
        key = json.dumps([name, args], sort_keys=True, ensure_ascii=False)
        identity = hashlib.sha256(key.encode()).hexdigest()[:24]
        self.actions[identity] = {"name": name, "args": args}
        self.descriptions[identity] = description[:500]

    def file(self, path: str, line: int = 1, snippet: str = ""):
        if self.local(path):
            # Equivalent overlapping read windows are one candidate, not dozens
            # of actions which reread the same source region under different ids.
            for action in self.actions.values():
                if action["name"] == "read_file" and action["args"]["path"] == path:
                    if abs(action["args"]["offset"] - max(1, line - 8)) < 40:
                        return
            self.add("read_file", {"path": path, "offset": max(1, line - 8), "limit": 80}, f"{path} {snippet}")

    def observe(self, remaining: int) -> dict:
        options = [{"id": "ready", "tool": "ready", "argument": "", "description": "deliver evidence"},
                   {"id": "defer", "tool": "defer", "argument": "", "description": "request assistance"}]
        for identity, action in self.actions.items():
            if identity not in self.used:
                options.append({"id": identity, "tool": action["name"],
                                "argument": json.dumps(action["args"], ensure_ascii=False),
                                "description": lexical(self.descriptions[identity])})
        return {"task": lexical(self.task), "feedback": lexical(self.feedback),
                "evidence": lexical(self.evidence), "remaining": remaining, "candidates": options}

    def result(self, identity: str, output: str):
        action = self.actions[identity]
        self.used.add(identity)
        self.feedback = f"{action['name']} {json.dumps(action['args'])} {output[:1500]}"
        self.evidence = (self.evidence + "\n" + self.feedback)[-MAX_OUTPUT:]
        if action["name"] == "search_files":
            for line in output.splitlines()[:24]:
                match = re.match(r"(.+?):(\d+):\s*(.*)", line)
                if match:
                    self.file(match[1], int(match[2]), match[3])
        elif action["name"] == "list_dir":
            for line in output.splitlines()[:24]:
                match = re.match(r"\[(file|dir)\] (.+)", line)
                if match and self.local(match[2]) and not any(p.startswith(".") for p in Path(match[2]).parts):
                    if match[1] == "file":
                        self.file(match[2])
                    else:
                        self.add("list_dir", {"path": match[2]}, match[2])


async def prefetch(*, task: str, root: Path, tools: dict, worker: str, checkpoint: str, invoke, allow_execution=True, enabled_check=None):
    """Yield existing tool SSE payloads plus internal record/terminal payloads.

    Only caller-authorized tools in the bound root can be executed. Worker output
    is an opaque candidate id, never a shell command or arbitrary tool arguments.
    """
    process = None
    try:
        if enabled_check is not None and not await enabled_check():
            yield {"type": "snn_prefetch", "status": "disabled", "steps": 0, "llm_calls": 0}
            return
        binary, model = Path(worker), Path(checkpoint)
        if not binary.is_absolute() or not model.is_absolute():
            raise ValueError("SNN worker/checkpoint require absolute paths")
        manifest = json.loads(await asyncio.to_thread(model.with_suffix(".prefetch.json").read_text))
        digest = await asyncio.to_thread(lambda: hashlib.sha256(model.read_bytes()).hexdigest())
        if manifest.get("adapter") != VERSION or manifest.get("sha256") != digest:
            raise ValueError("SNN adapter/checkpoint mismatch")
        process = await asyncio.create_subprocess_exec(str(binary), str(model), stdin=asyncio.subprocess.PIPE,
                                                      stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        model_data = json.loads(await asyncio.to_thread(model.read_text))
        state = Candidates(task, root, set(tools), learned_actions(model_data, root))
        approved = execution_prefix(model_data, task, root) if allow_execution else []
        remaining_bytes = 64 * 1024
        for step in range(6):
            if step and (step >= MAX_AUTONOMOUS_CALLS or step >= len(approved)):
                yield {"type": "snn_prefetch", "status": "defer", "reason": "execution_budget", "steps": step, "llm_calls": 0}
                return
            if remaining_bytes <= 0:
                yield {"type": "snn_prefetch", "status": "budget_exhausted", "steps": step, "llm_calls": 0}
                return
            request = {"new_task": step == 0, "observation": state.observe(6 - step)}
            process.stdin.write((json.dumps(request, ensure_ascii=False) + "\n").encode())
            await process.stdin.drain()
            line = await asyncio.wait_for(process.stdout.readline(), timeout=3)
            selected = json.loads(line)["candidate_id"]
            if selected in {"ready", "defer"}:
                yield {"type": "snn_prefetch", "status": selected, "steps": step, "llm_calls": 0}
                return
            if selected not in state.actions or selected in state.used:
                raise ValueError("SNN selected an unavailable candidate")
            action = state.actions[selected]
            if enabled_check is not None and not await enabled_check():
                yield {"type": "snn_prefetch", "status": "disabled", "steps": step, "llm_calls": 0}
                return
            if not approved:
                yield {"type": "snn_prefetch", "status": "shadow", "reason": "unverified_scenario" if allow_execution else "context_required",
                       "proposed_tool": action["name"], "steps": 0, "llm_calls": 0}
                return
            if canonical_action(root, action["name"], action["args"]) != approved[step]:
                yield {"type": "snn_prefetch", "status": "blocked", "reason": "unreviewed_action", "steps": step, "llm_calls": 0}
                return
            if action["name"] in {"read_file", "list_dir"} and not state.local(action["args"]["path"]):
                raise ValueError("SNN path left the bound workspace")
            identity = "snn-" + uuid.uuid4().hex
            yield {"type": "tool_start", "name": action["name"], "input": action["args"], "source": "snn"}
            try:
                output = bounded_output(str(await asyncio.wait_for(invoke(tools[action["name"]], action["args"]), timeout=10)))
                ok = not output.startswith(("not found", "is a directory", "不是目录", "读取失败", "搜索失败", "列举失败", "正则无效", "工具执行错误", "当前运行无法"))
            except Exception as exc:
                output, ok = f"工具执行错误: {exc}", False
            encoded = output.encode("utf-8")
            if len(encoded) > min(16_000, remaining_bytes):
                limit = min(16_000, remaining_bytes)
                marker = b"\n[SNN evidence output truncated]"
                output = (encoded[:max(0, limit - len(marker))].decode("utf-8", errors="ignore")
                          + marker[:limit].decode("ascii"))
            remaining_bytes -= len(output.encode("utf-8"))
            yield {"type": "tool_end", "name": action["name"], "output": output, "ok": ok, "source": "snn"}
            yield {"type": "__snn_record__", "id": identity, **action, "output": output, "ok": ok,
                   "observation": request["observation"], "selected": selected, "checkpoint": str(model)}
            if not ok:
                yield {"type": "snn_prefetch", "status": "defer", "reason": "tool_failed", "steps": step + 1, "llm_calls": 0}
                return
            state.result(selected, output)
        yield {"type": "snn_prefetch", "status": "budget_exhausted", "steps": 6, "llm_calls": 0}
    except Exception as exc:
        yield {"type": "snn_prefetch", "status": "fallback", "reason": str(exc)[:300], "llm_calls": 0}
    finally:
        if process is not None:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            await process.wait()
