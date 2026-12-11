"""上下文工作点：按窗口分档，而不是单一 70% 比例。

为什么不再用 ``window * 0.70``（留档，避免又改回去）：

* 1M 窗口 → 734K 阈值，而实测单 run 输入在 90K–190K 之间，压缩机制**一次都没
  触发过**。窗口是能力上限，不是该装多少。「能装」不等于「该装」：长上下文存在
  注意力衰减，稳定在 200K 上下比塞满 1M 更准，成本也更低。
* 32K 窗口 → 22K 预算，而 system prompt + 工具 schema 的基线实测就有 59K，
  任何比例都装不下。小窗口的真正瓶颈是基线（工具 schema 占 61.5%），不是历史。

所以分三档：小窗口按比例留（基线占比太高，只能如此）、中等窗口按比例留更多、
大窗口用**绝对工作点**封顶，不跟着窗口线性放大。

窗口未知时回落固定值——沿用原来的 60K，因为它对未知窗口是保守值。
"""

from __future__ import annotations

# 窗口分档边界：以「模型能吃多少」划，不以「厂商宣传多少」划。
_SMALL_WINDOW_TOKENS = 64_000
_MID_WINDOW_TOKENS = 256_000

# 大窗口的工作点：超过这个数不给更多，靠台账与检索兜住更早的内容。
_LARGE_WORKING_SET_TOKENS = 200_000

# 窗口未知时的兜底（原 _FALLBACK_HISTORY_TOKENS）。
_FALLBACK_TOKENS = 60_000

# 小窗口：基线占掉大半，历史只能分到一半。
_SMALL_RATIO = 0.50
# 中等窗口：基线占比降下来，历史可以分到六成。
_MID_RATIO = 0.60


def working_set_tokens(window_tokens: int | None, max_output_tokens: int | None = None) -> int:
    """返回整轮 prompt（含 system 与工具 schema）的目标上限，单位 token。

    语义与原先的 ``_history_token_budget`` 一致：调用方拿 ``estimate_prompt_tokens``
    与之比较，超过就该裁历史。改的只是这个数字怎么算出来。
    """
    if not window_tokens:
        return _FALLBACK_TOKENS
    usable = max(0, int(window_tokens) - (max_output_tokens or 0))
    if window_tokens <= _SMALL_WINDOW_TOKENS:
        return int(usable * _SMALL_RATIO)
    if window_tokens <= _MID_WINDOW_TOKENS:
        return int(usable * _MID_RATIO)
    return min(usable, _LARGE_WORKING_SET_TOKENS)


def baseline_exceeds_window(
    window_tokens: int | None, baseline_tokens: int | None
) -> bool:
    """基线（system + 工具 schema）是否已经装不下窗口。

    这不是压缩能解决的问题：历史压到零也还是超窗。调用方据此打日志，
    让「小窗口要裁工具 schema」这件事在运行时可被看见，而不是靠猜。
    """
    if not window_tokens or not baseline_tokens:
        return False
    return baseline_tokens >= window_tokens
