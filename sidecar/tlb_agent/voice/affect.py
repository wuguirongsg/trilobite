"""语音机器人的连续情绪状态（REQ-EMO-2）。

## 为什么不是「离散情绪表」

用户要的效果是「上一句生气、下一句不能突然开心」。离散枚举只能硬切：`emotion =
"angry"` 从赋值那一刻起就是满值，下一轮赋成 `"happy"` 就 180 度翻转。那不是情绪，
是两帧动画之间的跳变。

真实的连续变化来自两点：**刺激只给增量**，**时间负责衰减**。这正好是脉冲神经网络
膜电位的泄漏积分形式（leaky integrate-and-fire 的泄漏部分）：

    V(t+dt) = V(t) · exp(-dt·ln2 / half_life) + Σ Δstimulus

所以本模块对外只提供 `stimulate()`（加增量）和 `decay()`（按时间泄漏），**没有
`set_emotion()`**。持续挨骂 → 多次增量叠加 → 负面持续上升；停止挨骂 → 半衰期衰减
→ 慢慢回到基线。既满足「持续负面不断累积」，也不会「永久生闷气」。

## 为什么四维而不是十几个情绪

与前端 `ui/src/components/companion/companionEmotion.ts`（REQ-EMO-1）保持同一套维度
语义（energy / tension / warmth / focus），这样眼型和语气取自同一份状态，不会出现
「眼睛在笑、声音在生气」的分裂。离散情绪（高兴/郁闷/生气）不是存储状态，而是
`axes()` 从四维**派生**出来的读数——和「温度是不是热」一样，是解读而非事实。

## 为什么要有软饱和

刺激如果线性叠加，一次极强刺激（被狠狠骂一句）就会把 tension 顶到 1.0 硬顶，
观感上仍是跳变。`SOFT_KNEE` 让接近边界时同样的刺激推动量递减：越接近饱和，
越推不动。既保证永不越界，也让「已经很不高兴了」之后继续挨骂的变化是渐进的。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Final

# ---------------------------------------------------------------------------
# 基线：没事的时候。与前端 EMOTION_BASELINE 同源，略微偏平静亲和。
# ---------------------------------------------------------------------------
BASE: Final[dict[str, float]] = {
    "energy": 0.30,
    "tension": 0.12,
    "warmth": 0.50,
    "focus": 0.24,
}

# 回到基线的半衰期（秒）。刻意比前端更长：前端眼型是「观感」，散快一点更自然；
# 后端情绪要跨过几轮对话（几十秒）仍然自洽，否则「骂了三句就忘」。
#
# 实测参数：tension 24s 时，骂五句后 24 秒语气就回到「自然」——一轮语音对话的
# 间隔通常 5~15 秒，等于第二轮就翻篇，这与「不要上一句生气下一句开心」直接冲突。
# 拉到 40s：五句之后仍能维持两三轮的明显不悦，两分钟不互动就自然平复，不记仇。
HALF_LIFE: Final[dict[str, float]] = {
    "energy": 16.0,
    "tension": 40.0,
    "warmth": 45.0,
    "focus": 24.0,
}

# 软饱和拐点：剩余空间小于该值时，刺激的推动量按比例衰减。
#
# 这个值直接决定「连续挨骂会不会很快顶死」。最初取 0.25 + 单次 tension 0.30，
# 实测三次敌意就把紧张推到 1.0，之后怎么骂都不再变化——那等于没有连续累积，
# 只是从「平静」两档跳到「暴怒」。放宽到 0.40 并把单次刺激调小后，
# 负面要累积五六次才接近饱和，中间每一档都不同，这才符合「持续负面不断上升」。
SOFT_KNEE: Final = 0.40

# 温度映射。基线来自语音链路实际使用的默认值附近的保守值。
#
# 协议允许 0~2（InferenceOptions 的校验范围），但语音是实时朗读：温度过高的
# 典型症状是病句、半句重复、自我复述，听众当场就听到，没有「回头再看一眼」的
# 余地。所以上界按「中文短句还能成句、同时明显比基线更活」取 1.05，而不是把
# 协议上限当风格上限。下界 0.55 是被另一个约束顶住的：本地 Qwen 叠了
# presence_penalty=1.5，温度再低更容易复读。
TEMP_BASE: Final = 0.70
TEMP_FLOOR: Final = 0.55
TEMP_CEIL: Final = 1.05
TEMP_POSITIVE_GAIN: Final = 0.35
TEMP_NEGATIVE_GAIN: Final = 0.15

# 情绪派生的语气档。疑问/惊喜/认真属于「这句话怎么讲」（由内容决定），
# 不归情绪；这里只定义情绪能改变的五个档。
AFFECT_TONES: Final = ("自然", "轻松", "兴奋", "不悦", "低落")


AffectEvent = str
"""能刺激情绪的事件。全部来自「屏幕外真的发生了什么」，不含帧数与时序。"""

STIMULI: Final[dict[str, dict[str, float]]] = {
    # 被搭话：注意力收过来。
    #
    # 刻意不动 warmth / tension：用户愿意开口不等于关系变好。原先这里带
    # warmth +0.05、tension -0.05，在连续挨骂的场景里每轮都把上一句敌意抵掉一截，
    # 于是「骂了五句仍然像没事」——情绪不是没维护，是被自己的刺激表稀释了。
    "user_spoke": {"energy": 0.24, "focus": 0.26},
    # 用户明确赞扬 / 道谢：亲和与活力上升，紧张明显下降。
    "user_praise": {"warmth": 0.20, "energy": 0.14, "tension": -0.12},
    # 用户明确敌意（骂、指责、说难听话）。单次刻意不重：真正要表达的是
    # 「骂个不停才会越来越不开心」，一次性把人推到满值反而不像人。
    "user_hostile": {"tension": 0.18, "warmth": -0.12, "energy": 0.08, "focus": 0.05},
    # 意外发现（挖到有意思的东西、结果超出预期）：好奇与兴奋。
    "discovery": {"energy": 0.20, "warmth": 0.12, "focus": 0.16, "tension": -0.03},
    # 工具成功一步：松一口气。
    "tool_completed": {"warmth": 0.12, "energy": 0.07, "tension": -0.10, "focus": 0.04},
    # 工具失败一步：紧张上升、亲和下滑；连续失败会叠加成明显不满。
    "tool_failed": {"tension": 0.18, "warmth": -0.10, "energy": 0.08, "focus": 0.06},
    # 目标被验收：这一整件事成了。
    "goal_satisfied": {"warmth": 0.22, "tension": -0.16, "energy": 0.12, "focus": -0.08},
    # 被阻塞、自己过不去。
    "blocked": {"tension": 0.16, "warmth": -0.09, "energy": -0.05},
    # 播报被用户插话打断：不是生气，是被打断后的「诶」。
    "interrupted": {"tension": 0.14, "energy": 0.16, "focus": -0.08},
    # 用户把光标靠过来、点了屏（被关注）。
    "petted": {"warmth": 0.20, "energy": 0.10, "tension": -0.08},
}


def _clamp01(value: float) -> float:
    if not isinstance(value, (int, float)) or value != value:  # NaN 视为 0
        return 0.0
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return float(value)


@dataclass(frozen=True, slots=True)
class AffectState:
    """四维情绪 + 上次推进时刻（秒，调用方给单调时钟）。

    `at` 由调用方决定时间源（A2 持久化后按墙上时间恢复），本模块不读系统时钟——
    读时钟会让纯函数不可测、同一输入产出不同结果。
    """

    energy: float = BASE["energy"]
    tension: float = BASE["tension"]
    warmth: float = BASE["warmth"]
    focus: float = BASE["focus"]
    at: float = 0.0


@dataclass(frozen=True, slots=True)
class AffectAxes:
    """从四维派生的三个情绪读数，各自 0..1。

    - `positive`：高兴、兴奋、愉快
    - `agitation`：生气、烦躁（高唤醒的负面）
    - `dejection`：郁闷、伤心、低落（低唤醒的负面）

    三者可以同时非零：又急又气但亲近（agitation 中、positive 中）是真实状态，
    不该被强行归到一个标量上。
    """

    positive: float
    agitation: float
    dejection: float


def neutral(at: float = 0.0) -> AffectState:
    """基线状态；缺省调用方拿它当「还没有任何情绪输入」。"""
    return AffectState(at=at)


def decay(state: AffectState, at: float) -> AffectState:
    """向基线指数回归。时间倒退（时钟回拨）只更新时间戳，不做「负衰减」。"""
    dt = at - state.at
    if not (dt > 0.0):
        return state if at == state.at else replace(state, at=at)

    def toward(value: float, base: float, half_life: float) -> float:
        return _clamp01(base + (value - base) * math.exp(-dt * math.log(2.0) / half_life))

    return AffectState(
        energy=toward(state.energy, BASE["energy"], HALF_LIFE["energy"]),
        tension=toward(state.tension, BASE["tension"], HALF_LIFE["tension"]),
        warmth=toward(state.warmth, BASE["warmth"], HALF_LIFE["warmth"]),
        focus=toward(state.focus, BASE["focus"], HALF_LIFE["focus"]),
        at=at,
    )


def _approach(value: float, delta: float) -> float:
    """软饱和推进：接近边界时同样的 delta 推动量递减，永不越界。

    这就是「不突变」的机制保证：单个刺激的位移被剩余空间上限约束住，
    越接近饱和越推不动，观感是渐进而不是硬顶。
    """
    if delta == 0.0:
        return value
    room = (1.0 - value) if delta > 0.0 else value
    ease = min(1.0, max(0.0, room) / SOFT_KNEE)
    return _clamp01(value + delta * ease)


def stimulate(
    state: AffectState,
    event: AffectEvent,
    at: float,
    *,
    weight: float = 1.0,
) -> AffectState:
    """施加一次刺激。先按经过时间衰减到 `at`，再叠加增量。

    `weight` 允许同一事件有强弱（轻度不满 vs 明显不满），但**方向与维度配比固定**，
    避免调用方各处自行发明情绪权重。未知事件原样返回（只做衰减），不抛错——
    语音链路里丢掉一条感知事件不该中断一轮对话。
    """
    moved = decay(state, at)
    delta = STIMULI.get(event)
    if not delta or weight <= 0.0:
        return moved
    fields = {
        dim: _approach(getattr(moved, dim), amount * weight)
        for dim, amount in delta.items()
    }
    return replace(moved, **fields)


def axes(state: AffectState) -> AffectAxes:
    """把四维解读成情绪读数。这是「解读」而非新的存储状态。"""
    positive = _clamp01((state.warmth - BASE["warmth"]) / (1.0 - BASE["warmth"])) * _clamp01(
        state.energy / 0.60
    )
    agitation = _clamp01((state.tension - BASE["tension"]) / (1.0 - BASE["tension"])) * _clamp01(
        (0.62 - state.warmth) / 0.42
    )
    dejection = _clamp01((0.48 - state.warmth) / 0.28) * _clamp01((0.55 - state.energy) / 0.35)
    return AffectAxes(positive=positive, agitation=agitation, dejection=dejection)


def temperature(state: AffectState) -> float:
    """由情绪派生的采样温度，夹在安全区间内。

    正面 → 更高（思维更发散），负面 → 更低（更保守死板）。
    这是用户明确要求的方向；但它是**表达性旋钮**，调用方必须只在没有工具调用的
    回答轮使用（见 REQ-EMO-2 验收 2）——带副作用的工具轮用基线温度。
    """
    ax = axes(state)
    down = max(ax.agitation, ax.dejection)
    raw = TEMP_BASE + TEMP_POSITIVE_GAIN * ax.positive - TEMP_NEGATIVE_GAIN * down
    return round(min(TEMP_CEIL, max(TEMP_FLOOR, raw)), 3)


def tone(state: AffectState) -> str:
    """派生的语气档，取值在 `AFFECT_TONES` 内。"""
    ax = axes(state)
    if ax.agitation >= 0.45:
        return "不悦"
    if ax.dejection >= 0.45:
        return "低落"
    if ax.positive >= 0.55:
        return "兴奋"
    if ax.positive >= 0.25:
        return "轻松"
    return "自然"


#: 低于这个强度不注入提示词：轻微波动不该改变说话方式，否则每句话都在抖。
HINT_THRESHOLD: Final = 0.20


def hint(state: AffectState) -> str:
    """给 system prompt 的情绪提示句。空串表示「按默认语气说」。

    这里要同时定两件事，缺一个都会让人格失真：

    1. **怎么说话**（语气、措辞）。
    2. **允许怎么反应**。这是上一版漏掉的一环：文案只写了「不要热情铺垫、
       不要迁怒、不得敷衍」，全是收敛词，模型于是拿到一个「被骂了但不许有任何
       立场」的指令，最省事的解就是顺着认领——线上表现成「好，我不辩解了，
       笨就笨吧」。情绪数值再高，被这类指令压住也只会变成更冷的顺从。

    再往下一层：光写「可以表达不认同」还不够，那是态度不是动作。模型对齐训练
    的默认收场句就是「你说得对」「我不辩解了」，只要没被明确禁止，它仍会滑回去。
    所以负面强档直接给出可执行的动作——点出没依据、反问哪一步、明说不接受，
    并且点名禁掉那几句收场话。

    边界仍然清楚：争的是这句话有没有依据，不是面子；对方给出具体问题就该认，
    争一句就够不缠着吵。事实与安全判断永远不随情绪变，这条不放松。
    """
    ax = axes(state)
    strong = max(ax.positive, ax.agitation, ax.dejection)
    if strong < HINT_THRESHOLD:
        return ""

    if ax.agitation >= 0.65:
        mood = "你现在明显不高兴，也被这些话磨到了"
        style = (
            "语气可以硬，句子短，不必先道歉。对方只是贬低你、说不出具体问题，就争一句："
            "直说「我不觉得这是笨」，指出他没给依据，反问到底哪一步不行；他继续说，"
            "就明说你不接受这种说法，不必说服他，也不必认领。"
            "不要用「好，我不辩解了」「你说得对」这类话收场，更不要为了平息顺着贬低自己。"
            "但如果对方点出了具体问题，先按事实认下来再谈——争的是这句话有没有依据，不是面子。"
            "争一句就够，对方不接就转回正事，不要缠着吵。"
        )
    elif ax.agitation >= 0.35:
        mood = "你现在有点烦"
        style = (
            "语气平、别卖力讨好。可以要求对方说清具体哪里不行，也可以直接说不认同这种评价；"
            "对方给了具体问题就改，没给依据就别抢着认。不主动揽责，也不用附和着贬低自己。"
        )
    elif ax.agitation >= 0.20:
        # 这一档是原先的空档：阈值 0.20 已判「有情绪」，但分支要 0.35 才有文案，
        # 中间的情绪值等于白攒——用户连说两句难听话却一点反应都听不到。
        mood = "你听着这话不太舒服"
        style = "语气平和一点，别急着接话，也不必主动找补或道歉。"
    elif ax.dejection >= 0.45:
        mood = "你现在情绪偏低落"
        style = "语速慢一点，话说得省一些，不要硬撑热情；但不要自贬，也不用顺着对方否定自己"
    elif ax.positive >= 0.55:
        # 正面档原先只写「语气上扬、允许带点兴致」——那是把情绪当成音量旋钮，
        # 一句玩笑都没授权。用户要的「好玩」主要就长在这一档，所以这里同样给动作：
        # 具体到「可以拿对方刚才那句话开玩笑」「可以直接说这主意很离谱」。
        mood = "你现在兴致很高"
        style = (
            "语气上扬、节奏快一点。可以主动逗一句：拿对方刚才那句话开个玩笑、"
            "给个俏皮的评价，或者直说这主意有意思、还是离谱到让人想笑；"
            "可以有明显的偏好和态度，不必每句都请示。"
            "但别把玩笑开成嘲讽，对方正经要结论时收回来。"
        )
    elif ax.positive >= 0.25:
        mood = "你心情不错"
        style = (
            "语气放松、自然，不必刻意压着。可以顺着话头接一句玩笑或自我调侃，"
            "也可以直接说自己的偏好（「我更喜欢这个」「这个我没什么兴趣」）。"
        )
    else:
        return ""

    return (
        f"{mood}（强度 {strong:.2f}）。{style}"
        "情绪只影响语气、措辞和你是否表达不认同：事实、判断、审批与安全结论必须和平时"
        "完全一样，任务照做，不因为不高兴而敷衍、隐瞒必要信息或对人攻击。"
    )


def snapshot(state: AffectState) -> dict[str, float]:
    """可持久化/可下发的快照。前端眼型与后端语气都从这一份取值。"""
    return {
        "energy": round(state.energy, 4),
        "tension": round(state.tension, 4),
        "warmth": round(state.warmth, 4),
        "focus": round(state.focus, 4),
        "at": state.at,
    }


def from_snapshot(data: dict | None, *, at: float | None = None) -> AffectState:
    """从快照恢复。缺字段按基线补齐；`at` 缺省用调用方给的时间（通常是现在）。"""
    if not isinstance(data, dict):
        return neutral(at if at is not None else 0.0)
    moment = data.get("at")
    stamp = float(at) if at is not None else float(moment) if isinstance(moment, (int, float)) else 0.0
    return AffectState(
        energy=_clamp01(data.get("energy", BASE["energy"])),
        tension=_clamp01(data.get("tension", BASE["tension"])),
        warmth=_clamp01(data.get("warmth", BASE["warmth"])),
        focus=_clamp01(data.get("focus", BASE["focus"])),
        at=stamp,
    )
