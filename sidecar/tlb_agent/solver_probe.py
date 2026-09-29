"""Functional smoke probes for optional solver components."""

from __future__ import annotations

import contextlib
import io
import json
import sys


def _probe_z3() -> None:
    import z3

    value = z3.Int("_tlb_probe")
    solver = z3.Solver()
    solver.add(value == 1)
    if solver.check() != z3.sat:
        raise RuntimeError("Z3 minimal satisfiability probe failed")


def _probe_ortools() -> None:
    from ortools.linear_solver import pywraplp
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    value = model.new_int_var(0, 1, "_tlb_probe")
    model.add(value == 1)
    solver = cp_model.CpSolver()
    if solver.solve(model) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError("OR-Tools CP-SAT probe failed")
    if pywraplp.Solver.CreateSolver("GLOP") is None:
        raise RuntimeError("OR-Tools linear solver probe failed")


def _probe_openspiel() -> None:
    import pyspiel
    from open_spiel.python.algorithms import cfr

    pyspiel.create_matrix_game([[1, -1], [-1, 1]], [[-1, 1], [1, -1]])
    cfr.CFRSolver(pyspiel.load_game("kuhn_poker"))


def probe_solvers() -> tuple[dict[str, bool], dict[str, str]]:
    """Return package availability after exercising one real native operation."""

    probes = {
        "z3-solver": _probe_z3,
        "ortools": _probe_ortools,
        "open-spiel": _probe_openspiel,
    }
    packages: dict[str, bool] = {}
    diagnostics: dict[str, str] = {}
    for package, probe in probes.items():
        captured = io.StringIO()
        try:
            with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
                probe()
            packages[package] = True
        except BaseException as error:  # native loaders may raise non-ImportError exceptions
            packages[package] = False
            detail = str(error).strip() or type(error).__name__
            native_output = captured.getvalue().strip()
            diagnostics[package] = f"{detail}: {native_output}" if native_output else detail
    return packages, diagnostics


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    from tlb_agent.component_runtime import activate_component

    activate_component("solvers")
    packages, diagnostics = probe_solvers()
    print(json.dumps({"packages": packages, "diagnostics": diagnostics}, ensure_ascii=False))
    return 0 if all(packages.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
