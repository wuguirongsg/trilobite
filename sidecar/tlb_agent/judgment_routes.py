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
#
# 注意：问题必须显式锚定「这句话」这个字段。早期把上下文与转写拼成一段文本，
# 结果"小T，帮我看下现在几点了"被判成「在跟别人说 0.78」——state 里没有说明
# 小T 就是在场的助手，模型把名字当成了另一个人。现在场景与转写分开给，
# 并让 wake_name 只作用于「这句话」，避免场景里的名字把唤醒判定顶成 1。
VOICE_ADDRESSEE_QUESTIONS: dict[str, Noul] = {
    "wake_name": Noul(
        "「这句话」中是否出现对语音助手的直接称呼，例如“小T”“小提”“晓T”这类近音叫法。只判断「这句话」本身，"
        "不要因为「场景」里提到助手名字就算命中。",
        yes_description="这句话里出现针对助手名字或明显近音的叫法。",
        no_description="这句话里没有叫助手的名字。",
    ),
    "addressed": Noul(
        "说话人是否在向「场景」里那个 AI 语音助手提问或下达请求，而不是在跟其他人讲话、自言自语或只是感叹。",
        yes_description="在向身边的助手发问、要求或求助。",
        no_description="在跟别人说话、自言自语或自言自语式感叹。",
    ),
    "third_party": Noul(
        "「这句话」是否明显是对另一个人（不是这个 AI 助手）说的：包括叫别人的名字、安排家务、转述别人的话、"
        "日常寒暄。如果它是在向助手提问或下请求，则为否。",
        yes_description="明显在跟另一个具体的人交流。",
        no_description="在跟助手说话，或没有明确的第三人称对象。",
    ),
    "follows_up": Noul(
        "「这句话」是否在延续或回应上一轮与助手的对话，包括省略主语的追问（例如“那后来呢”）。"
        "若状态里给了「前几句」，据此判断；没有给则给低分。",
        yes_description="在接续上一轮与助手的对话。",
        no_description="是独立的新话题或不针对助手。",
    ),
    # 措辞曾为「是否要求立刻得到回应」，实测把「想马上知道答案」和「紧急/危险」
    # 混在一起：\"这破系统又卡了\"拿到 0.60，把融合分推过了阈值。改为只问紧急/危险，
    # 「要不要马上答」交给判停与播报逻辑。
    # 「停不停下来」和「冲谁说的」是两个不同的问题，必须拆成两条。这条只看句子
    # 自身的完整度：中文口语里被切断的信号很明确（以“然后/就是/所以/因为”收尾、
    # 话尾悬着没落地）。注意 Noul 是概率分类不是推理，阈值取得严，灰区一律当成说完。
    "sentence_complete": Noul(
        "「这句话」本身是否已经说完、意思能独立成立；还是明显说到一半被打断了——"
        "例如以“然后”“就是”“所以”“因为”“而且”这类连接词收尾，或话尾悬着没有落地。"
        "只判断「这句话」自己的完整程度，不管它是不是在对助手说话。",
        yes_description="这句话意思完整，已经说完。",
        no_description="明显说到一半，话没落地。",
    ),
    "urgent": Noul(
        "「这句话」是否包含紧急或危险信号：人身安危、设备故障、明确时限（如“马上”“十分钟内”“着火了”）。"
        "仅仅是希望马上得到回答，不算紧急。",
        yes_description="包含紧急或危险信号。",
        no_description="不包含紧急或危险信号。",
    ),
}


def _preset_state(transcript: str, recent: list[str] | None = None) -> dict[str, Any]:
    """预设判定使用的结构化状态：场景、上文、转写各占一列。

    「前几句」必须单独成列，绝不能拼进「这句话」——早期把上下文和转写拼成一段，
    模型会把上文当成正在说的话（"小T，现在几点"曾被判成在跟别人说）。
    """
    state: dict[str, Any] = {
        "场景": "说话人在自己家里说话；屋里有一个 AI 语音助手，用户平时叫它“小T”，可能还有其他人或电视声。",
        "这句话": transcript,
    }
    lines = [line for line in (recent or []) if line][:6]
    if lines:
        state["前几句"] = lines
    return state



# 「测试连接」在网关不提供 GET /models 时用的最小判定问题：答案对错无所谓，
# 只要返回带 noul 的 answers 就说明 Key 与端点都通了。
_PROBE_QUESTION = Noul(
    "「这句话」里是否出现了阿拉伯数字「1」。",
    yes_description="这句话里出现数字 1。",
    no_description="这句话里没有出现数字 1。",
)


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
    # 最近几轮对话（"用户：…" / "助手：…"），单独成列给模型做上下文，不拼进 state
    recent: list[str] = Field(default_factory=list)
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
    """验证 Key 与端点是否可用，返回账号可用的模型 id 与延迟。

    官方端点同时提供 ``GET /models``，先走它拿到真实模型清单。但聚合网关
    （例如 OpenCode 的 ``/inference/systemone/v1``）只暴露 ``POST /systemone``，
    ``/models`` 直接 404——404 说明的是"这个网关不列模型"，不是"Key 或端点错了"。
    因此 404 时降级成一次最小判定：能拿到 answers 就证明链路可用，只是模型清单为空。
    401/429/网络错误仍然如实失败，不做降级。
    """
    client = _client_or_400(req.model, req.base_url)
    note: str | None = None
    try:
        models = await client.list_models()
    except JevError as e:
        message = str(e)
        if "API 错误 404" not in message:
            raise HTTPException(status_code=502, detail=message) from e
        try:
            await client.judge("现在是下午 1 点。", {"probe": _PROBE_QUESTION})
        except JevError as probe_error:
            raise HTTPException(
                status_code=502,
                detail=f"{message}；改用最小判定探测也失败：{probe_error}",
            ) from probe_error
        models = []
        note = "该网关不提供 GET /models（404），已改用一次最小判定探测：Key 与端点可用。"
    return {
        "ok": True,
        "elapsed_ms": round(client.last_elapsed_ms or 0.0, 1),
        "models": models,
        "base_url": client._base_url,  # noqa: SLF001 - 回显配置便于核对
        "note": note,
    }


@router.post("/evaluate")
async def evaluate(req: EvaluateRequest) -> dict[str, Any]:
    """用真实转写试跑判定，返回每条问题的概率与三档结论。"""
    questions = _build_questions(req)
    if not questions:
        raise HTTPException(status_code=400, detail="questions 为空，且未指定 preset")
    # 预设判定把场景与转写分开给：只给一段纯转写时，模型会猜"小T"是谁。
    state: Any = _preset_state(req.state, req.recent) if req.preset == "voice_addressee" else req.state
    client = _client_or_400(req.model, req.base_url)
    try:
        answers = await client.judge(state, questions)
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
        "state_sent": state,
        "results": results,
    }
