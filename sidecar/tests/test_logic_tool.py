"""Z3 逻辑推理工具 solve_with_z3 回归测试。

设计文档：docs/design/agent-logic-reasoning-z3.md
"""

from inknote_agent.tools import logic as logic_mod

_SMALL_PUZZLE_CODE = """
from z3 import *
red, green, blue = Ints('red green blue')
A, B, C = Ints('A B C')
s = Solver()
s.set(unsat_core=True)
for group in [[red, green, blue], [A, B, C]]:
    s.add(Distinct(group))
    for v in group:
        s.add(v >= 1, v <= 3)
s.assert_and_track(green == blue - 1, "c1")
s.assert_and_track(A == red, "c2")
s.assert_and_track(B == 1, "c3")
s.assert_and_track(Abs(C - B) == 1, "c4")
result = s.check()
print("求解状态:", result)
if result == sat:
    m = s.model()
    print("变量取值:", m)
    print("c1:", "满足" if is_true(m.eval(green == blue - 1)) else "不满足")
    print("c2:", "满足" if is_true(m.eval(A == red)) else "不满足")
    print("c3:", "满足" if is_true(m.eval(B == 1)) else "不满足")
    print("c4:", "满足" if is_true(m.eval(Abs(C - B) == 1)) else "不满足")
"""

_UNSAT_CODE = """
from z3 import *
x = Int('x')
s = Solver()
s.set(unsat_core=True)
s.assert_and_track(x > 5, "太大")
s.assert_and_track(x < 3, "太小")
result = s.check()
print("求解状态:", result)
if result == unsat:
    print("矛盾的条件子集:", s.unsat_core())
"""

_ZEBRA_PUZZLE_CODE = """
from z3 import *
red, green, ivory, yellow, blue = Ints('red green ivory yellow blue')
english, swede, dane, norwegian, german = Ints('english swede dane norwegian german')
tea, coffee, milk, beer, water = Ints('tea coffee milk beer water')
pm, dh, blends, bm, prince = Ints('pm dh blends bm prince')
dog, bird, cat, horse, zebra = Ints('dog bird cat horse zebra')

s = Solver()
s.set(unsat_core=True)

groups = [
    [red, green, ivory, yellow, blue],
    [english, swede, dane, norwegian, german],
    [tea, coffee, milk, beer, water],
    [pm, dh, blends, bm, prince],
    [dog, bird, cat, horse, zebra],
]
for group in groups:
    s.add(Distinct(group))
    for v in group:
        s.add(v >= 1, v <= 5)

s.assert_and_track(english == red, "条件1")
s.assert_and_track(swede == dog, "条件2")
s.assert_and_track(dane == tea, "条件3")
s.assert_and_track(green == ivory - 1, "条件4")
s.assert_and_track(green == coffee, "条件5")
s.assert_and_track(pm == bird, "条件6")
s.assert_and_track(yellow == dh, "条件7")
s.assert_and_track(milk == 3, "条件8")
s.assert_and_track(norwegian == 1, "条件9")
s.assert_and_track(Abs(blends - cat) == 1, "条件10")
s.assert_and_track(Abs(horse - dh) == 1, "条件11")
s.assert_and_track(bm == beer, "条件12")
s.assert_and_track(german == prince, "条件13")
s.assert_and_track(Abs(norwegian - blue) == 1, "条件14")
s.assert_and_track(Abs(blends - water) == 1, "条件15")

result = s.check()
print("求解状态:", result)
if result == sat:
    m = s.model()
    conds = [
        ("条件1", english == red), ("条件2", swede == dog), ("条件3", dane == tea),
        ("条件4", green == ivory - 1), ("条件5", green == coffee), ("条件6", pm == bird),
        ("条件7", yellow == dh), ("条件8", milk == 3), ("条件9", norwegian == 1),
        ("条件10", Abs(blends - cat) == 1), ("条件11", Abs(horse - dh) == 1),
        ("条件12", bm == beer), ("条件13", german == prince),
        ("条件14", Abs(norwegian - blue) == 1), ("条件15", Abs(blends - water) == 1),
    ]
    for label, expr in conds:
        print(label, "满足" if is_true(m.eval(expr)) else "不满足")
    print("德国人养斑马:", is_true(m.eval(german == zebra)))
    print("挪威人喝水:", is_true(m.eval(norwegian == water)))
elif result == unsat:
    print("矛盾的条件子集:", s.unsat_core())
"""


def test_small_puzzle_solves_and_self_verifies():
    result = logic_mod.solve_with_z3.invoke({"code": _SMALL_PUZZLE_CODE})
    assert "sat" in result
    assert "不满足" not in result


def test_unsat_reports_contradiction_core():
    result = logic_mod.solve_with_z3.invoke({"code": _UNSAT_CODE})
    assert "unsat" in result
    assert "太大" in result
    assert "太小" in result


def test_zebra_puzzle_regression():
    """经典斑马谜题回归：验证著名结论——德国人养斑马，挪威人喝水。"""
    result = logic_mod.solve_with_z3.invoke({"code": _ZEBRA_PUZZLE_CODE})
    assert "sat" in result
    assert "不满足" not in result
    assert "德国人养斑马: True" in result
    assert "挪威人喝水: True" in result


def test_import_restricted_to_z3_only():
    result = logic_mod.solve_with_z3.invoke({"code": "import os\nprint(os.getcwd())"})
    assert "执行错误" in result
    assert "z3" in result


def test_no_output_hints_missing_print():
    result = logic_mod.solve_with_z3.invoke({"code": "x = 1 + 1"})
    assert "无输出" in result


def test_execution_timeout_returns_graceful_message(monkeypatch):
    monkeypatch.setattr(logic_mod, "_EXEC_TIMEOUT_SECONDS", 0.05)
    busy_loop_code = """
total = 0
for i in range(200000000):
    total += i
print(total)
"""
    result = logic_mod.solve_with_z3.invoke({"code": busy_loop_code})
    assert "超时" in result
