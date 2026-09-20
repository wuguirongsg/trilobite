"""Project development process guidance (A layer).

Soft, evolvable guidance for project-bound runs: a compact seven-phase
step-rules table plus a current-step emphasis. It tells the Agent *when* to do
what (add requirements / split tasks / write docs / write the dev log / request
verification).

It does **not** grant permissions and does **not** enforce gates — those live in
the immutable runtime layer (completion gate + authorization). Keep this honest:
never present it as enforcement.
"""

from __future__ import annotations

STEP_ORDER = ("discover", "design", "plan", "build", "verify", "release", "retro")

_STEP_INDEX = " → ".join(STEP_ORDER)

_STEPS: dict[str, str] = {
    "discover": "澄清范围与成功标准；把需求写入 requirements（每条带验收标准）；不确定先问，不臆测。",
    "design": "有方案取舍时写设计文档；把“决定了什么 / 为什么 / 替代方案”记入开发日志。",
    "plan": "把需求拆成 tasks（绑定 req_id 与验收标准、标依赖）；不要跳过验收标准直接开工。",
    "build": "执行改动；源码修改带 expected_hash；保持范围，不动无关文件。",
    "verify": "用证据验证（程序化 / 独立 / 人工）；完成只能以可核对证据主张，提交“请验收”。",
    "release": "验收通过后打包 / 写交付说明，固定版本。",
    "retro": "写开发日志（决策 / 约束 / 已否决 / 下一步）。",
}

_ALIASES = {
    "需求": "discover", "分析": "discover", "discover": "discover", "discovery": "discover",
    "设计": "design", "design": "design",
    "计划": "plan", "规划": "plan", "plan": "plan", "planning": "plan",
    "开发": "build", "构建": "build", "实现": "build", "build": "build", "impl": "build", "develop": "build",
    "验证": "verify", "测试": "verify", "verify": "verify", "test": "verify",
    "发布": "release", "交付": "release", "release": "release", "deliver": "release",
    "复盘": "retro", "回顾": "retro", "retro": "retro",
}

_GLOBAL_DISCIPLINE = (
    "全局纪律：\n"
    "- 完成由证据定义，只能以可核对证据主张完成，并如实给出未验证范围。\n"
    "- 越范围、不可逆、高风险的写操作先确认再执行。\n"
    "- 需求、任务、文档、日志是同一过程的不同产出口，不得只改代码不留痕。\n"
    "- 重要决策 / 约束用 append_dev_log 沉淀；回读历史用 search_dev_log。"
)

_HEADER = "【项目开发过程指导（软引导，不是门控）】"


def normalize_phase(raw: str) -> str:
    """Map a free-text project stage to one of the seven phases, else ''."""
    value = (raw or "").strip().lower()
    if value in _STEPS:
        return value
    for key, phase in _ALIASES.items():
        if key in value:
            return phase
    return ""


def build_process_section(phase: str = "") -> str:
    resolved = normalize_phase(phase)
    lines = [
        _HEADER,
        "先判断改动规模，再决定走哪条路径：",
        "- 快修路径（直接做）：单点 bug 修复、文案/样式/字符调整、意图明确且无行为/接口/数据变更 → 直接改，不必先登记需求；改完简述即可。",
        "- 正式路径（走过程）：新增功能、跨文件改动、改接口或数据模型、范围或成功标准有歧义、多步骤、高风险/不可逆 → 先 discover 登记需求（带验收标准），再 plan → build → verify → retro。",
        "- 拿不准规模时先问一句再动手。",
        "正式路径的阶段规则：",
        "- 用户提出新增/修改功能、目标或问题（有实质变更）→ discover：先澄清并登记需求（带验收标准）。",
        "- 需求已确认、要落地 → plan：拆任务（绑定需求与验收标准）。",
        "- 有任务要做 → build：按范围执行。",
        "- 声称做完 → verify：用证据验证并提交“请验收”（完成须有可核对证据）。",
        "- 一次工作收尾 → retro：写开发日志（决策 / 约束 / 下一步）。",
        f"过程：{_STEP_INDEX}",
    ]
    if resolved:
        lines.append(f"当前阶段：{resolved} —— {_STEPS[resolved]}")
    else:
        lines.append("先根据用户意图与上方“运行起始摘要”判断当前处于哪一步，再遵守该步规则。")
    lines.append("各步规则：")
    for name in STEP_ORDER:
        if name == resolved:
            continue
        lines.append(f"- {name}: {_STEPS[name]}")
    lines.append(_GLOBAL_DISCIPLINE)
    return "\n".join(lines)


def process_event(phase: str = "") -> dict:
    resolved = normalize_phase(phase)
    return {
        "type": "process_guidance_loaded",
        "phase": resolved or "unknown",
        "steps": list(STEP_ORDER),
        "summary": _STEPS.get(resolved, ""),
    }
