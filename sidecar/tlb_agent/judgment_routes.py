"""判断模型（TypeSafe Jev / System One）设置与试跑端点。

Jev 不是对话模型：它接受 `state` + 若干 typed question，返回概率分布，不生成
文本。因此这里只提供两个能力，不进入对话链路：

- ``POST /judgment/probe``    验证 Key 与端点，返回账号可用模型与延迟
- ``POST /judgment/evaluate`` 用真实转写试跑一组判定，返回概率与延迟

本轮目的是**先量出中文口语的判定质量**：语音是否采纳判定结果由 REQ-193 决定，
在此之前对现有语音行为零影响。
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from tlb_agent.integrations.typesafe import Choice, JevError, Noul, Score, get_jev_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/judgment")

# 官方置信度文档建议的起点：0.7 判是、0.3 判否，中间留给调用方自己的分支。
NO_THRESHOLD = 0.3
YES_THRESHOLD = 0.7


# 语音"是否该应答"的预设问题集。每个问题只问一个可瞬时判断的点：
# 官方明确要求把复合判断拆成原子问题，在代码里组合，而不是让模型一次权衡。
VOICE_ADDRESSEE_QUESTIONS: dict[str, Noul] = {
    "wake_name": Noul(
        "会话转录里是否出现对语音助手的称呼，例如“小T”“小提”“晓T”这类近音叫法。",
        yes_description="出现了针对助手名字或明显近音的叫法。",
        no_description="没有出现对助手名字的叫法。",
    ),
    "addressed": Noul(
        "这句话的说话人是否在向身边在场的 AI 语音助手提问或下达请求（而不是在跟其他人讲话、自言自语或只是感叹）。",
        yes_description="在向身边的助手发问、要求或求助。",
        no_description="在跟别人说话、自言自语或自言自语式感叹。",
    ),
    "third_party": Noul(
        "这句话是否明显是讲给另一个人听的（第三人称指代、日常生活事务、转述、寒暄）。",
        yes_description="明显在跟另一个人交流。",
        no_description="不是在跟另一个人交流。",
    ),
    "follows_up": Noul(
        "这句话是否在延续或回应上一轮与助手的对话，包括省略主语的追问（例如“那后来呢”）。",
        yes_description="在接续上一轮与助手的对话。",
        no_description="是独立的新话题或不针对助手。",
    ),
    "urgent": Noul(
        "这句话是否要求立刻得到回应（明确时限、求助、故障或危险信号）。",
        yes_description="要求立刻回应。",
        no_description="可以稍后回应或不要求回应。",
    ),
}


class ProbeRequest(BaseModel):
    model: str | None = None
    base_url: str | None = None


class QuestionSpec(BaseModel):
    """一条判定问题。`criteria` 的含义随 type 变化：

    - noul：``{"yes": "...", "no": "..."}``（可选，细化是非边界）
    - choice：``{"key": "描述", ...}``
    - score：``["级1", "级2", ...]``（按程度升序，2~10 级）
    """

    id: str
    type: Literal["noul", "choice", "score"]
    instructions: str
    criteria: Any | None = None


class EvaluateRequest(BaseModel):
    state: str
    # preset="voice_addressee" 时忽略 questions，直接跑内置的 5 个 noul
    preset: str | None = None
    questions: list[QuestionSpec] = Field(default_factory=list)
    model: str | None = None
    base_url: str | None = None


def verdict(probability: float) -> str:
    """按官方起点阈值给出三档判断，中间不强行归边。"""
    if probability >= YES_THRESHOLD:
        return "yes"
    if probability <= NO_THRESHOLD:
        return "no"
    return "uncertain"


def _build_questions(req: EvaluateRequest) -> dict[str, Noul | Choice | Score]:
    if req.preset == "voice_addressee":
        return dict(VOICE_ADDRESSEE_QUESTIONS)
    out: dict[str, Noul | Choice | Score] = {}
    for spec in req.questions:
        if spec.type == "noul":
            criteria = spec.criteria if isinstance(spec.criteria, dict) else {}
            out[spec.id] = Noul(
                spec.instructions,
                yes_description=str(criteria.get("yes", "") or ""),
                no_description=str(criteria.get("no", "") or ""),
            )
        elif spec.type == "choice":
            if not isinstance(spec.criteria, dict) or not spec.criteria:
                raise HTTPException(status_code=400, detail=f"choice 问题 {spec.id} 缺少 criteria 选项")
            out[spec.id] = Choice(spec.instructions, {str(k): str(v) for k, v in spec.criteria.items()})
        else:
            if not isinstance(spec.criteria, list):
                raise HTTPException(status_code=400, detail=f"score 问题 {spec.id} 的 criteria 需要字符串数组")
            out[spec.id] = Score(spec.instructions, [str(x) for x in spec.criteria])
    return out


def _client_or_400(model: str | None, base_url: str | None):
    client = get_jev_client(model=model, base_url=base_url)
    if client is None:
        raise HTTPException(
            status_code=400,
            detail="未配置 TypeSafe API Key：请在设置 → LLM 服务 → 判断模型 中填写并保存，然后重启 AI 引擎",
        )
    return client


@router.post("/probe")
async def probe(req: ProbeRequest) -> dict[str, Any]:
    """验证 Key 与端点是否可用，返回账号可用的模型 id 与延迟。"""
    client = _client_or_400(req.model, req.base_url)
    try:
        models = await client.list_models()
    except JevError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {
        "ok": True,
        "elapsed_ms": round(client.last_elapsed_ms or 0.0, 1),
        "models": models,
        "base_url": client._base_url,  # noqa: SLF001 - 回显配置便于核对
    }


@router.post("/evaluate")
async def evaluate(req: EvaluateRequest) -> dict[str, Any]:
    """用真实转写试跑判定，返回每条问题的概率与三档结论。"""
    questions = _build_questions(req)
    if not questions:
        raise HTTPException(status_code=400, detail="questions 为空，且未指定 preset")
    client = _client_or_400(req.model, req.base_url)
    try:
        answers = await client.judge(req.state, questions)
    except JevError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e

    model_used = answers.pop("model", None)
    results: dict[str, Any] = {}
    for qid, payload in answers.items():
        prob = payload.get("noul") if isinstance(payload, dict) else None
        results[qid] = {
            "answer": payload,
            "verdict": verdict(float(prob)) if isinstance(prob, (int, float)) else None,
        }
    logger.info("judgment evaluate: model=%s questions=%d", model_used, len(results))
    return {
        "ok": True,
        "model": model_used,
        "elapsed_ms": round(client.last_elapsed_ms or 0.0, 1),
        "thresholds": {"no": NO_THRESHOLD, "yes": YES_THRESHOLD},
        "results": results,
    }
