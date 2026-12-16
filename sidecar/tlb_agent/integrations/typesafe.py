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

_DEFAULT_BASE_URL = "https://api.typesafe.ai/v1"
# 兼容旧常量名（文档/注释里仍以 _API_URL 指代判定端点）
_API_URL = f"{_DEFAULT_BASE_URL}/systemone"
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


@dataclass(frozen=True)
class Box:
    """在图片里定位目标，返回归一化到 0~1 的四条边（相对左上角）。

    官方标注 Dreamer-ready，且需要 Jev 1.14 及以上（jev-1.13 会拒绝）。
    响应形如 {"type":"box","box":{"top":0.05,"bottom":0.3,"left":0.35,"right":0.65},"confidence":0.7}。
    """

    instructions: str

    def to_payload(self) -> dict[str, Any]:
        return {"type": "box", "instructions": self.instructions}


def get_jev_client(model: str | None = None, base_url: str | None = None) -> JevClient | None:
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
    return JevClient(api_key=key, model=model or _DEFAULT_MODEL, base_url=base_url or _DEFAULT_BASE_URL)


def _parse_models(data: Any) -> list[dict[str, Any]]:
    """兼容 ``{"models": [...]}`` / ``{"data": [...]}`` / 裸数组三种形态。

    官方 ``GET /v1/models`` 当前返回 ``{"models": [{"name": "jev-latest", ...}]}``；
    早期只认 ``data`` 字段，导致「测试连接」在签名正常时报「响应缺少模型列表」。
    """
    items: Any = data
    if isinstance(data, dict):
        items = data.get("models")
        if items is None:
            items = data.get("data")
    if not isinstance(items, list):
        raise JevError(f"响应缺少模型列表: {str(data)[:300]}")
    out: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, dict):
            out.append(
                {k: item.get(k) for k in ("id", "name", "description", "created") if item.get(k) is not None}
            )
        elif isinstance(item, str):
            out.append({"id": item})
    return out


class JevClient:
    """异步判定客户端。一次请求并行评估全部问题（官方 speculative fan-out）。"""

    def __init__(self, api_key: str, model: str = _DEFAULT_MODEL, base_url: str = _DEFAULT_BASE_URL) -> None:
        self._api_key = api_key
        self._model = model
        self._base_url = (base_url or _DEFAULT_BASE_URL).rstrip("/")
        # 最近一次调用的耗时（毫秒），供设置页「测试连接」显示延迟
        self.last_elapsed_ms: float | None = None

    async def list_models(self) -> list[dict[str, Any]]:
        """列出账号可用的模型（GET /v1/models），用于「测试连接」。"""
        import time as _time

        started = _time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
                resp = await client.get(
                    f"{self._base_url}/models",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                )
        except httpx.HTTPError as e:
            raise JevError(f"网络错误: {type(e).__name__}: {e}") from e
        self.last_elapsed_ms = (_time.perf_counter() - started) * 1000.0

        if resp.status_code == 401:
            raise JevError("鉴权失败（401）：检查 TypeSafe API Key")
        if resp.status_code >= 400:
            raise JevError(f"API 错误 {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        return _parse_models(data)

    async def judge(
        self,
        state: str | dict[str, Any] | list[str],
        questions: dict[str, Noul | Choice | Score | Box],
        assets: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """评估一组问题，返回 {question_key: 判定结果}。

        结果字段（以 2024-xx 真实响应实测为准，非文档示意）：
        - noul:   {"type": "noul", "noul": 0.99}   —— noul 为回答"是"的概率
        - choice: {"type": "choice", "choice": "billing", "confidence": 0.65,
                   "probabilities": {key: p, ...}}  —— 完整分布
        - score:  {"type": "score", "score": 2.06, "confidence": 0.8,
                   "legend": {...}, "probabilities": {...}}  —— 概率加权分
        - box:    {"type": "box", "box": {"top","bottom","left","right"},
                   "confidence": 0.7}  —— 归一化到 0~1 的框（需 Jev 1.14+）
        注：noul 响应不带 confidence；choice/score 带。choice 的 confidence
        语义是"第一名与次名的分离度"，0.6~0.7 已属可用。
        另有顶层 model 字段回报实际版本号（如 "jev-1.13.0"，审计用）。

        assets: 图片资产表 {引用串: {"type":"image","format":"jpeg","data_base64":...}}。
        带图请求必须显式开启官方的 Danger-Zone 开关，这里统一补上请求头，
        避免调用方漏带被 400 拒绝。
        """
        if not questions:
            raise JevError("questions 不能为空")

        payload: dict[str, Any] = {
            "model": self._model,
            "state": state,
            "questions": {k: q.to_payload() for k, q in questions.items()},
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if assets:
            payload["assets"] = assets
            # 官方要求：任何含图（或 Box）请求都带这个头，缺失会被直接拒绝
            headers["TypeSafe-Danger-Zone-Images"] = "true"

        import time as _time

        started = _time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
                resp = await client.post(
                    f"{self._base_url}/systemone",
                    headers=headers,
                    json=payload,
                )
        except httpx.HTTPError as e:
            # 网络层故障（DNS/TLS/超时/连接重置）统一包装，调用方只需捕获 JevError
            raise JevError(f"网络错误: {type(e).__name__}: {e}") from e

        self.last_elapsed_ms = (_time.perf_counter() - started) * 1000.0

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
