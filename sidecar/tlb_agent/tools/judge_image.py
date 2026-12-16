"""图片判定工具：用判断模型（TypeSafe Jev / System One）对图片做结构化判定。

与 read_image 的分工：
- read_image 走 Vision LLM，产出自然语言描述，适合「看到了什么」；
- judge_image 走 Jev，产出带概率的是/否、选项分布、打分与 Box 定位，
  单次约 1~5 秒、成本约 $0.0002，适合「是不是 / 哪个 / 打几分 / 在哪」，
  且不依赖主模型或 Vision 模型配置。

官方文档: https://docs.typesafe.ai/images
注意：图片与 Box 能力被官方标为 Dreamer-ready（实验档），格式、答案与限制可能随
版本变动；因此结果一律带概率与阈值判定，模糊区间要交回 read_image 复核。
"""

from __future__ import annotations

import base64
import io
import json
import logging
import uuid
from pathlib import Path
from typing import Any

from langchain_core.tools import StructuredTool
from PIL import Image, ImageOps

from tlb_agent.core.paths import data_root
from tlb_agent.integrations.typesafe import (
    _DEFAULT_MODEL,
    Box,
    Choice,
    JevError,
    Noul,
    Score,
    get_jev_client,
)
from tlb_agent.tools.vision import _resolve_image_path, _run_coroutine_sync

logger = logging.getLogger("tlb_agent.tools.judge_image")

# 官方限制：单边 280~1568 px、整图像素 78,400~2,458,624、单文件 <16 MiB。
# 这里只做「落进范围」的缩放/补白，超限平台会直接拒绝请求。
_MIN_SIDE = 280
_MAX_SIDE = 1568
_MAX_IMAGE_BYTES = 16 * 1024 * 1024

# 与 judgment_routes 同一套阈值口径：0.7 判是、0.3 判否，中间留给复核。
_NO_THRESHOLD = 0.3
_YES_THRESHOLD = 0.7

_TYPESAFE_DANGER_ZONE = "图片 / Box 属于官方 Dreamer-ready 能力"


# ── 图片预处理 ──


def _to_rgb(img: Image.Image) -> Image.Image:
    """统一成 RGB；带透明通道的图铺白底，避免 convert 把透明区变黑。"""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.split()[-1])
        return canvas
    return img.convert("RGB")


def prepare_image(path: Path | io.BytesIO) -> tuple[bytes, dict[str, Any]]:
    """把任意本地图片整理成 Jev 能收的样子：baseline JPEG、边长落进限制内。

    返回 (jpeg_bytes, meta)。meta 里记录原始尺寸与最终尺寸，便于报告改了什么。
    """
    with Image.open(path) as raw:
        fixed = ImageOps.exif_transpose(raw)  # 官方不会自动纠正 EXIF 旋转
        orig_w, orig_h = fixed.size
        img = _to_rgb(fixed)

    # 先按长边缩到 1568 以内
    longest = max(img.size)
    if longest > _MAX_SIDE:
        scale = _MAX_SIDE / longest
        img = img.resize(
            (max(1, round(img.width * scale)), max(1, round(img.height * scale))),
            Image.LANCZOS,
        )

    # 缩完后短边若仍低于 280，居中补白到 280（极窄长图无法靠缩放两头同时满足）
    w, h = img.size
    if min(w, h) < _MIN_SIDE:
        new_w = max(w, _MIN_SIDE)
        new_h = max(h, _MIN_SIDE)
        canvas = Image.new("RGB", (new_w, new_h), (255, 255, 255))
        canvas.paste(img, ((new_w - w) // 2, (new_h - h) // 2))
        img = canvas

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88, optimize=True)  # PIL 默认 baseline
    data = buf.getvalue()
    if len(data) > _MAX_IMAGE_BYTES:
        raise ValueError(f"图片压缩后仍有 {len(data)} 字节，超过 16MB 上限")

    meta = {
        "orig_size": [orig_w, orig_h],
        "sent_size": [img.width, img.height],
        "bytes": len(data),
    }
    return data, meta


# ── 配置读取（宿主 config.json 的 judgment 段） ──


def _judgment_config() -> dict[str, Any]:
    """读宿主 config.json 的 judgment 段（只读，不含密钥）。

    密钥仍走环境变量 TLB_TYPESAFE_API_KEY（宿主注入），这里只取 model / base_url /
    enabled。文件不存在或解析失败时返回空字典，由调用方按默认值降级。
    """
    try:
        cfg_path = data_root() / "config.json"
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 - 读不到配置就按「未配置」处理
        logger.debug("读取 judgment 配置失败: %s", e)
        return {}
    section = data.get("judgment")
    return section if isinstance(section, dict) else {}


def _needs_box(questions: list[tuple[str, Any]]) -> bool:
    return any(isinstance(q, Box) for _, q in questions)


def _model_for_request(configured: str, needs_box: bool) -> tuple[str, str]:
    """Box 问题需要 Jev 1.14+；配置里锁了更低版本时临时升到 1.14 并给出说明。"""
    if not needs_box:
        return configured, ""
    # 形如 jev-1.13 / jev-1.13.0 / jev-latest
    parts = configured.split("-")[-1].split(".")
    try:
        major, minor = int(parts[0]), int(parts[1])
    except (ValueError, IndexError):
        return configured, ""  # jev-latest 或未知别名，交给服务端决定
    if (major, minor) >= (1, 14):
        return configured, ""
    bumped = "jev-1.14"
    return bumped, f"配置模型 {configured} 不支持 Box，本次改用 {bumped}"


# ── 问题构造 ──

_TYPE_ALIASES = {
    "noul": "noul",
    "yes_no": "noul",
    "yesno": "noul",
    "bool": "noul",
    "boolean": "noul",
    "choice": "choice",
    "choose": "choice",
    "classify": "choice",
    "score": "score",
    "rating": "score",
    "box": "box",
    "bbox": "box",
    "locate": "box",
}


def _normalize_questions(raw: Any) -> dict[str, Noul | Choice | Score | Box]:
    """把工具入参（list[dict]）转成 Jev 问题对象。

    每项形如：{"key": "has_error", "type": "noul", "question": "屏幕里是否有红色报错？"}
    可选 "yes"/"no" 补描述；choice 需 "options"（list 或 dict）；score 需 "criteria"（2~10 项）。
    """
    if not raw:
        raise ValueError("questions 不能为空")
    if not isinstance(raw, list):
        raise ValueError("questions 必须是列表，每项是一个问题对象")

    out: dict[str, Noul | Choice | Score | Box] = {}
    for i, item in enumerate(raw):
        if isinstance(item, str):
            item = {"question": item}
        if not isinstance(item, dict):
            raise ValueError(f"第 {i + 1} 个问题不是对象: {type(item).__name__}")

        text = str(item.get("question") or item.get("instructions") or "").strip()
        if not text:
            raise ValueError(f"第 {i + 1} 个问题缺少 question 文本")

        key = str(item.get("key") or f"q{i + 1}").strip() or f"q{i + 1}"
        if key in out:
            raise ValueError(f"问题 key 重复: {key}")

        qtype = _TYPE_ALIASES.get(str(item.get("type") or "noul").strip().lower(), "noul")
        if qtype == "noul":
            out[key] = Noul(
                text,
                yes_description=str(item.get("yes") or ""),
                no_description=str(item.get("no") or ""),
            )
        elif qtype == "choice":
            options = item.get("options")
            if isinstance(options, list) and options:
                criteria = {str(o): str(o) for o in options}
            elif isinstance(options, dict) and options:
                criteria = {str(k): str(v) for k, v in options.items()}
            else:
                raise ValueError(f"问题 {key} 是 choice，需要非空 options")
            out[key] = Choice(text, criteria)
        elif qtype == "score":
            criteria = item.get("criteria") or item.get("options") or []
            if not isinstance(criteria, list):
                raise ValueError(f"问题 {key} 是 score，criteria 必须是列表")
            out[key] = Score(text, [str(c) for c in criteria])
        else:  # box
            out[key] = Box(text)
    return out


# ── 结果格式化 ──


def _verdict(p: float) -> str:
    if p >= _YES_THRESHOLD:
        return "是"
    if p <= _NO_THRESHOLD:
        return "否"
    return "不确定"


def _format_answers(answers: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for key, r in answers.items():
        if key == "model" or not isinstance(r, dict):
            continue
        rtype = r.get("type") or ""
        if rtype == "noul":
            p = r.get("noul")
            if isinstance(p, (int, float)):
                lines.append(f"- {key}: {_verdict(float(p))}（p(是)={p:.2f}）")
            else:
                lines.append(f"- {key}: {r}")
        elif rtype == "choice":
            probs = r.get("probabilities") or {}
            top = sorted(probs.items(), key=lambda kv: kv[1], reverse=True)[:3]
            dist = " / ".join(f"{k}={v:.2f}" for k, v in top)
            lines.append(
                f"- {key}: {r.get('choice')}（confidence={r.get('confidence')}，分布 {dist}）"
            )
        elif rtype == "score":
            lines.append(
                f"- {key}: {r.get('score')}（confidence={r.get('confidence')}，"
                f"区间 {r.get('legend')}）"
            )
        elif rtype == "box":
            box = r.get("box") or {}
            lines.append(
                f"- {key}: top={box.get('top')} bottom={box.get('bottom')} "
                f"left={box.get('left')} right={box.get('right')} "
                f"（归一化坐标，confidence={r.get('confidence')}）"
            )
        else:
            lines.append(f"- {key}: {r}")
    return lines


# ── 主入口 ──


async def judge_image_file(path: str, questions: list[dict]) -> str:
    """对本地图片跑一组 Jev 判定，返回给模型阅读的文字结果。"""
    try:
        file_path = _resolve_image_path(path)
    except ValueError as e:
        return f"错误: {e}"

    try:
        parsed = _normalize_questions(questions)
    except (ValueError, JevError) as e:
        return f"错误: {e}"

    cfg = _judgment_config()
    if cfg and cfg.get("enabled") is False:
        return (
            "错误: 判断模型未启用（设置 → LLM 服务 → 判断模型）。"
            "请改用 read_image，或请用户先启用。"
        )

    configured_model = cfg.get("model") or _DEFAULT_MODEL
    model, model_note = _model_for_request(configured_model, _needs_box(list(parsed.items())))
    client = get_jev_client(model=model, base_url=cfg.get("base_url") or None)
    if client is None:
        return (
            "错误: 未配置 TypeSafe API Key（TLB_TYPESAFE_API_KEY），"
            "判断模型不可用；请改用 read_image。"
        )

    try:
        data, meta = prepare_image(file_path)
    except Exception as e:  # noqa: BLE001 - 图片损坏/格式不支持统一回报
        return f"错误: 图片预处理失败: {e}"

    ref = str(uuid.uuid4())
    assets = {
        ref: {
            "type": "image",
            "format": "jpeg",
            "data_base64": base64.b64encode(data).decode("ascii"),
        }
    }
    state = {"image": ref}

    try:
        result = await client.judge(state=state, questions=parsed, assets=assets)
    except JevError as e:
        return f"错误: Jev 调用失败: {e}。请改用 read_image 复核。"

    lines = [
        f"【Jev 图片判定】实际模型={result.get('model')} 图片 "
        f"{meta['orig_size'][0]}×{meta['orig_size'][1]}"
        + (
            f" → {meta['sent_size'][0]}×{meta['sent_size'][1]}"
            if meta["orig_size"] != meta["sent_size"]
            else ""
        )
        + f"（{meta['bytes']} 字节 JPEG）",
    ]
    if model_note:
        lines.append(f"注: {model_note}")
    lines.extend(_format_answers(result))
    lines.append(
        "判定口径：noul 概率 ≥0.7 判是、≤0.3 判否，中间标「不确定」；"
        "标注「不确定」或需要细节时，请用 read_image 复核。"
    )
    return "\n".join(lines)


def _sync_judge_image(path: str, questions: list[dict]) -> str:
    return _run_coroutine_sync(judge_image_file(path, questions))


_JUDGE_IMAGE_DESCRIPTION = (
    "用判断模型（Jev）对图片做结构化判定：是/否概率、选项分布、打分或 Box 定位。\n"
    "比 read_image 快且便宜（单次约 1~5 秒），适合“是不是 / 哪个 / 打几分 / 在哪”；"
    "需要开放式描述时用 read_image。\n\n"
    "path: 图片路径（工作区相对路径或绝对路径）。\n"
    "questions: 问题列表，每项一个对象：\n"
    '  {"key": "has_error", "type": "noul", "question": "屏幕里是否出现红色报错文字？"}'
    "  —— type 可省，默认 noul；可加 \"yes\"/\"no\" 说明两个答案的口径。\n"
    '  {"key": "page", "type": "choice", "question": "当前是哪个界面？", '
    '"options": ["编辑器", "终端", "浏览器"]}\n'
    '  {"key": "tidiness", "type": "score", "question": "桌面整洁程度", '
    '"criteria": ["很乱", "较乱", "一般", "较整洁", "很整洁"]}\n'
    '  {"key": "face", "type": "box", "question": "在哭的那张脸"}\n'
    "注意：判断存在性（图里有没有 X）一律用 noul，不要用 choice 问「整体在发生什么」，"
    "后者会被画面中占多数的内容主导。"
)


judge_image = StructuredTool.from_function(
    func=_sync_judge_image,
    coroutine=judge_image_file,
    name="judge_image",
    description=_JUDGE_IMAGE_DESCRIPTION,
)
