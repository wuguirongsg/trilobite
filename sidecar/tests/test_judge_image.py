"""judge_image 工具测试：图片预处理、问题归一化、模型版本兜底、结果格式化。

不触网：Jev 客户端在测试里用假对象替换。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from PIL import Image

from tlb_agent.integrations.typesafe import Box, Choice, Noul, Score
from tlb_agent.tools import device_capture as cap_mod
from tlb_agent.tools import judge_image as ji


def _img(path: Path, size: tuple[int, int], mode: str = "RGB") -> Path:
    color = (200, 30, 30) if mode == "RGB" else (200, 30, 30, 128)
    Image.new(mode, size, color).save(path)
    return path


# ── 图片预处理 ──


def test_prepare_image_scales_down_long_edge(tmp_path):
    src = _img(tmp_path / "big.png", (3000, 1200))
    data, meta = ji.prepare_image(src)
    assert meta["orig_size"] == [3000, 1200]
    assert max(meta["sent_size"]) == 1568
    assert min(meta["sent_size"]) >= ji._MIN_SIDE
    img = Image.open(__import__("io").BytesIO(data))
    assert img.format == "JPEG"
    assert img.size == tuple(meta["sent_size"])


def test_prepare_image_pads_narrow_strip(tmp_path):
    src = _img(tmp_path / "strip.png", (2000, 100))
    _, meta = ji.prepare_image(src)
    # 缩到 1568 宽后高度只有 78 < 280，居中补白到 280
    assert meta["sent_size"] == [1568, 280]


def test_prepare_image_pads_tiny_image(tmp_path):
    src = _img(tmp_path / "tiny.png", (64, 64))
    _, meta = ji.prepare_image(src)
    assert meta["sent_size"] == [280, 280]


def test_prepare_image_rgba_gets_white_background(tmp_path):
    src = _img(tmp_path / "alpha.png", (300, 300), mode="RGBA")
    data, _ = ji.prepare_image(src)
    img = Image.open(__import__("io").BytesIO(data)).convert("RGB")
    r, g, b = img.getpixel((10, 10))
    # 半透明红铺在白底上应明显偏亮，而不是 convert 后的暗色
    assert r > 200 and g > 100 and b > 100


# ── 问题归一化 ──


def test_normalize_questions_maps_types():
    parsed = ji._normalize_questions([
        {"key": "has_error", "type": "noul", "question": "有报错吗？"},
        "第二问没有 key",
        {"key": "page", "type": "choice", "question": "哪个界面？", "options": ["编辑器", "终端"]},
        {"key": "tidy", "type": "score", "question": "整洁度", "criteria": ["乱", "一般", "整洁"]},
        {"key": "where", "type": "box", "question": "报错在哪"},
    ])
    assert list(parsed) == ["has_error", "q2", "page", "tidy", "where"]
    assert isinstance(parsed["has_error"], Noul)
    assert isinstance(parsed["page"], Choice)
    assert parsed["page"].criteria == {"编辑器": "编辑器", "终端": "终端"}
    assert isinstance(parsed["tidy"], Score)
    assert isinstance(parsed["where"], Box)


def test_normalize_questions_rejects_missing_text():
    with pytest.raises(ValueError):
        ji._normalize_questions([{"key": "x"}])


def test_normalize_questions_rejects_choice_without_options():
    with pytest.raises(ValueError):
        ji._normalize_questions([{"key": "x", "type": "choice", "question": "哪个？"}])


# ── 模型版本兜底 ──


def test_model_for_request_bumps_only_for_box():
    assert ji._model_for_request("jev-1.13", True)[0] == "jev-1.14"
    assert ji._model_for_request("jev-1.13.0", True)[0] == "jev-1.14"
    assert ji._model_for_request("jev-1.14", True)[0] == "jev-1.14"
    assert ji._model_for_request("jev-latest", True)[0] == "jev-latest"
    assert ji._model_for_request("jev-1.13", False)[0] == "jev-1.13"


# ── 端到端（假客户端） ──


class _FakeClient:
    def __init__(self):
        self.calls: list[dict] = []

    async def judge(self, state, questions, assets=None):
        self.calls.append({"state": state, "questions": questions, "assets": assets})
        return {
            "has_error": {"type": "noul", "noul": 0.92},
            "maybe": {"type": "noul", "noul": 0.5},
            "page": {
                "type": "choice",
                "choice": "终端",
                "confidence": 0.8,
                "probabilities": {"终端": 0.8, "编辑器": 0.2},
            },
            "model": "jev-1.14",
        }


def _data_root(tmp_path, monkeypatch, judgment: dict | None):
    root = tmp_path / "data"
    root.mkdir()
    if judgment is not None:
        (root / "config.json").write_text(
            json.dumps({"judgment": judgment}), encoding="utf-8"
        )
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(root))
    return root


def test_judge_image_file_sends_assets_and_formats(tmp_path, monkeypatch):
    _data_root(tmp_path, monkeypatch, {"enabled": True, "model": "jev-1.13"})
    src = _img(tmp_path / "shot.png", (400, 400))

    fake = _FakeClient()
    monkeypatch.setattr(ji, "get_jev_client", lambda **kw: fake)

    out = asyncio.run(
        ji.judge_image_file(
            str(src),
            [
                {"key": "has_error", "question": "屏幕里是否有红色报错？"},
                {"key": "maybe", "question": "不确定的那项"},
                {"key": "page", "type": "choice", "question": "哪个界面？", "options": ["终端", "编辑器"]},
            ],
        )
    )

    call = fake.calls[0]
    assert set(call["assets"]) == {call["state"]["image"]}
    asset = call["assets"][call["state"]["image"]]
    assert asset["type"] == "image" and asset["format"] == "jpeg"
    assert asset["data_base64"]
    assert set(call["questions"]) == {"has_error", "maybe", "page"}

    assert "jev-1.14" in out
    assert "has_error: 是（p(是)=0.92）" in out
    assert "maybe: 不确定（p(是)=0.50）" in out
    assert "page: 终端" in out
    assert "read_image 复核" in out


def test_judge_image_file_reports_missing_key(tmp_path, monkeypatch):
    _data_root(tmp_path, monkeypatch, {"enabled": True, "model": "jev-1.13"})
    monkeypatch.delenv("TLB_TYPESAFE_API_KEY", raising=False)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    src = _img(tmp_path / "shot.png", (300, 300))

    out = asyncio.run(ji.judge_image_file(str(src), ["有人吗？"]))
    assert "TLB_TYPESAFE_API_KEY" in out
    assert "read_image" in out


def test_judge_image_file_respects_disabled(tmp_path, monkeypatch):
    _data_root(tmp_path, monkeypatch, {"enabled": False, "model": "jev-1.13"})
    src = _img(tmp_path / "shot.png", (300, 300))

    out = asyncio.run(ji.judge_image_file(str(src), ["有人吗？"]))
    assert "未启用" in out


def test_judge_image_file_rejects_bad_questions(tmp_path, monkeypatch):
    _data_root(tmp_path, monkeypatch, {"enabled": True})
    src = _img(tmp_path / "shot.png", (300, 300))
    out = asyncio.run(ji.judge_image_file(str(src), []))
    assert out.startswith("错误")


# ── inspect_screen / inspect_camera 的 questions 分流 ──


def test_inspect_screen_questions_route_to_judge(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("TLB_VAULT_PATH", str(vault))
    shot = _img(vault / "shot.png", (300, 300))

    async def fake_capture(target="desktop"):
        return shot

    monkeypatch.setattr(cap_mod, "_do_screen_capture", fake_capture)

    seen = {}

    async def fake_judge(path, questions):
        seen["path"] = path
        seen["questions"] = questions
        return "【Jev 图片判定】mock"

    monkeypatch.setattr(cap_mod, "judge_image_file", fake_judge)

    out = asyncio.run(
        cap_mod.inspect_screen.ainvoke({
            "questions": [{"key": "has_error", "question": "是否有红色报错？"}],
            "target": "desktop",
        })
    )
    assert out == "【Jev 图片判定】mock"
    assert seen["path"] == str(shot)
    assert seen["questions"][0]["key"] == "has_error"
