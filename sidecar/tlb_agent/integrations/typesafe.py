"""TypeSafe Jev (System One) 判定模型适配器。

Jev 是判定模型，不是 LLM：只接受 state + typed questions，返回带概率的
结构化判定，不生成文本。因此它不能接入 get_llm()（BaseChatModel 契约），
而是作为独立的判定服务供代码直接调用。

官方文档: https://docs.typesafe.ai/api
端点: POST https://api.typesafe.ai/v1/systemone
认证: Authorization: Bearer <key>（凭据经 TLB_TYPESAFE_API_KEY 环境变量注入，
     与其他 TLB_* 密钥同通道，Agent 不读 keychain、不硬编码）

最小使用:
    from tlb_agent.integrations.typesafe import get_jev_client, Noul
    jev = get_jev_client()
    if jev is None:  # 未配置 key，调用方应降级
        ...
    result = await jev.judge(
        state="Hi, I've been trying to connect my Stripe account for 3 days...",
        questions={"urgency": Noul("Does this message express urgency?")},
    )
    # result["urgency"] -> {"type": "noul", "noul": 0.99}
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger("tlb_agent.integrations.typesafe")

_API_URL = "https://api.typesafe.ai/v1/systemone"
# 生产建议锁定版本（官方 models 文档：别名会随发版漂移，响应里的 model
# 字段会回报实际版本号，用于审计日志）。
_DEFAULT_MODEL = "jev-latest"
_TIMEOUT_S = 30.0


class JevError(Exception):
    """Jev 调用失败（网络/鉴权/参数/限流）。"""


@dataclass(frozen=True)
class Noul:
    """是/否判定。answer 为 "yes"/"no"，probability 为回答"是"的概率。"""

    instructions: str
    yes_description: str = ""
    no_description: str = ""

    def to_payload(self) -> dict[str, Any]:
        q: dict[str, Any] = {"type": "noul", "instructions": self.instructions}
        if self.yes_description or self.no_description:
            q["criteria"] = {"yes": self.yes_description, "no": self.no_description}
        return q


@dataclass(frozen=True)
class Choice:
    """从预定义选项中选一个。answer 为选中的 criterion key。"""

    instructions: str
    criteria: dict[str, str]  # key -> 描述

    def to_payload(self) -> dict[str, Any]:
        return {
            "type": "choice",
            "instructions": self.instructions,
            "criteria": dict(self.criteria),
        }


@dataclass(frozen=True)
class Score:
    """有序 rubric 打分（2~10 级），返回概率加权分（可落在级间）。"""

    instructions: str
    criteria: list[str]  # 按程度升序，2~10 项

    def to_payload(self) -> dict[str, Any]:
        if not 2 <= len(self.criteria) <= 10:
            raise JevError("Score.criteria 需要 2~10 项")
        return {
            "type": "score",
            "instructions": self.instructions,
            "criteria": list(self.criteria),
        }


def get_jev_client() -> JevClient | None:
    """按 TLB_* 凭据约定构造客户端；未配置 key 时返回 None（调用方降级）。

    兼容读取 TLB_TYPESAFE_API_KEY 与 TYPESAFE_API_KEY 两个变量名，
    前者与 sidecar 其他密钥通道一致，后者兼容官方 SDK 惯例。
    """
    import os

    key = (
        os.environ.get("TLB_TYPESAFE_API_KEY", "").strip()
        or os.environ.get("TYPESAFE_API_KEY", "").strip()
    )
    if not key:
        return None
    return JevClient(api_key=key)


class JevClient:
    """异步判定客户端。一次请求并行评估全部问题（官方 speculative fan-out）。"""

    def __init__(self, api_key: str, model: str = _DEFAULT_MODEL) -> None:
        self._api_key = api_key
        self._model = model

    async def judge(
        self,
        state: str | dict[str, Any] | list[str],
        questions: dict[str, Noul | Choice | Score],
    ) -> dict[str, dict[str, Any]]:
        """评估一组问题，返回 {question_key: 判定结果}。

        结果字段（以 2024-xx 真实响应实测为准，非文档示意）：
        - noul:   {"type": "noul", "noul": 0.99}   —— noul 为回答"是"的概率
        - choice: {"type": "choice", "choice": "billing", "confidence": 0.65,
                   "probabilities": {key: p, ...}}  —— 完整分布
        - score:  {"type": "score", "score": 2.06, "confidence": 0.8,
                   "legend": {...}, "probabilities": {...}}  —— 概率加权分
        注：noul 响应不带 confidence；choice/score 带。choice 的 confidence
        语义是"第一名与次名的分离度"，0.6~0.7 已属可用。
        另有顶层 model 字段回报实际版本号（如 "jev-1.13.0"，审计用）。
        """
        if not questions:
            raise JevError("questions 不能为空")

        payload = {
            "model": self._model,
            "state": state,
            "questions": {k: q.to_payload() for k, q in questions.items()},
        }

        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
                resp = await client.post(
                    _API_URL,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.HTTPError as e:
            # 网络层故障（DNS/TLS/超时/连接重置）统一包装，调用方只需捕获 JevError
            raise JevError(f"网络错误: {type(e).__name__}: {e}") from e

        if resp.status_code == 429:
            retry_after = resp.headers.get("retry-after", "?")
            raise JevError(f"限流（429），retry-after={retry_after}")
        if resp.status_code == 401:
            raise JevError("鉴权失败（401）：检查 TLB_TYPESAFE_API_KEY")
        if resp.status_code >= 400:
            raise JevError(f"API 错误 {resp.status_code}: {resp.text[:500]}")

        data = resp.json()
        answers = data.get("answers")
        if not isinstance(answers, dict):
            raise JevError(f"响应缺少 answers 字段: {str(data)[:500]}")

        out: dict[str, dict[str, Any]] = {}
        for key in questions:
            if key not in answers:
                raise JevError(f"响应缺少问题结果: {key}")
            out[key] = answers[key]
        out["model"] = data.get("model", self._model)
        return out

    async def judge_state(self, state: str, question: Noul) -> bool | None:
        """便捷方法：单个是/否判定，返回 True/False/None。

        None 表示概率过于居中（0.4~0.6 之间），调用方应走降级路径。
        """
        result = await self.judge(state, {"q": question})
        r = result["q"]
        p_yes = r.get("noul")
        if p_yes is None:
            raise JevError(f"响应缺少 noul 字段: {r}")
        if 0.4 <= p_yes <= 0.6:
            return None
        return p_yes > 0.6
