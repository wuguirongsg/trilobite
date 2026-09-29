"""沙箱子进程入口：stdin 读 JSON payload，stdout 写结果 JSON。

用法（由 async_exec 启动）：
  python -m tlb_agent.tools.sandbox_worker

stdin payload:
  {"sandbox": "z3"|"python"|"ortools", "code": "..."}

stdout result:
  {"output": "...", "error": null|"..."}
"""

from __future__ import annotations

import json
import sys


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw)
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"output": "", "error": f"invalid payload: {e}"}, ensure_ascii=False))
        return 1

    sandbox = payload.get("sandbox")
    code = payload.get("code")
    if sandbox not in ("z3", "python", "ortools", "openspiel") or not isinstance(code, str):
        print(json.dumps(
            {"output": "", "error": "payload must have sandbox ('z3'|'python'|'ortools'|'openspiel') and code (str)"},
            ensure_ascii=False,
        ))
        return 1

    from tlb_agent.component_runtime import activate_component

    activate_component("science" if sandbox == "python" else "solvers")
    from tlb_agent.tools.sandbox_common import (
        build_openspiel_builtins,
        build_ortools_builtins,
        build_python_builtins,
        build_z3_builtins,
        exec_sandboxed,
        maybe_setup_matplotlib,
    )

    if sandbox == "z3":
        builtins_dict = build_z3_builtins()
    elif sandbox == "ortools":
        builtins_dict = build_ortools_builtins()
    elif sandbox == "openspiel":
        builtins_dict = build_openspiel_builtins()
    else:
        maybe_setup_matplotlib(code)
        builtins_dict = build_python_builtins()

    output, error = exec_sandboxed(code, builtins_dict)
    print(json.dumps({"output": output, "error": error}, ensure_ascii=False))
    return 0 if error is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
