"""程序化视频脚本生成工具。

Agent 通过结构化文本描述生成分帧视频脚本，保存为 JSON + HTML 预览 + MP4（如果 ffmpeg 可用）。
适用于：教学视频、产品演示、数据报告、文字动画等不需要真实拍摄的内容。

技术特点：
- 纯 Python，无需 Node.js
- 生成浏览器可预览的 HTML 幻灯片
- 如果系统安装了 ffmpeg，自动渲染为 MP4 视频文件
- 笔记内可直接嵌入 <video> 标签播放
"""

from __future__ import annotations

import html
import json
import re as _re
import shutil
import subprocess
import textwrap
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

from tlb_agent.core.settings import AgentSettings


_SCENE_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{
    background: #0a0a0a;
    color: #fff;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: flex-start;
    min-height: 100vh;
    padding: 24px;
  }}
  .container {{
    width: {width}px;
    max-width: 100%;
    background: #111;
    border-radius: 12px;
    overflow: hidden;
    box-shadow: 0 20px 60px rgba(0,0,0,0.5);
  }}
  .frame {{
    width: {width}px;
    height: {height}px;
    display: none;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 48px;
    text-align: center;
    position: relative;
    overflow: hidden;
  }}
  .frame.active {{ display: flex; }}
  .frame-bg {{
    position: absolute;
    inset: 0;
    z-index: 0;
  }}
  .frame-content {{
    position: relative;
    z-index: 1;
    width: 100%;
  }}
  .frame-index {{
    position: absolute;
    top: 16px;
    right: 20px;
    font-size: 12px;
    color: rgba(255,255,255,0.3);
    z-index: 2;
  }}
  .frame-duration {{
    position: absolute;
    bottom: 16px;
    right: 20px;
    font-size: 11px;
    color: rgba(255,255,255,0.25);
    z-index: 2;
  }}
  h1 {{ font-size: 48px; font-weight: 700; line-height: 1.2; margin-bottom: 16px; letter-spacing: -0.02em; }}
  h2 {{ font-size: 36px; font-weight: 600; line-height: 1.3; margin-bottom: 14px; }}
  h3 {{ font-size: 28px; font-weight: 600; line-height: 1.4; margin-bottom: 12px; }}
  p {{ font-size: 22px; line-height: 1.6; color: rgba(255,255,255,0.85); max-width: 720px; margin: 0 auto; }}
  .subtitle {{ font-size: 20px; color: rgba(255,255,255,0.6); margin-top: 8px; }}
  .bullet-list {{ text-align: left; display: inline-block; margin-top: 16px; }}
  .bullet-list li {{ font-size: 20px; line-height: 1.8; color: rgba(255,255,255,0.85); margin-left: 24px; }}
  .divider {{ width: 60px; height: 3px; background: linear-gradient(90deg, #4f46e5, #06b6d4); margin: 20px auto; border-radius: 2px; }}
  .badge {{
    display: inline-block;
    padding: 6px 14px;
    border-radius: 20px;
    font-size: 13px;
    font-weight: 500;
    background: rgba(79, 70, 229, 0.2);
    color: #818cf8;
    margin-bottom: 16px;
  }}
  .progress {{
    display: flex;
    gap: 4px;
    justify-content: center;
    padding: 16px;
    background: #1a1a1a;
  }}
  .progress-dot {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #333;
    cursor: pointer;
    transition: background 0.3s;
  }}
  .progress-dot.active {{ background: #4f46e5; }}
  .controls {{
    display: flex;
    justify-content: center;
    gap: 12px;
    padding: 12px 16px 16px;
    background: #1a1a1a;
  }}
  button {{
    padding: 8px 20px;
    border: none;
    border-radius: 6px;
    background: #333;
    color: #fff;
    font-size: 14px;
    cursor: pointer;
    transition: background 0.2s;
  }}
  button:hover {{ background: #444; }}
  button.primary {{ background: #4f46e5; }}
  button.primary:hover {{ background: #4338ca; }}
  .info {{
    padding: 12px 16px;
    background: #1a1a1a;
    border-top: 1px solid #222;
    font-size: 12px;
    color: #666;
    text-align: center;
  }}
  @media (max-width: 600px) {{
    h1 {{ font-size: 32px; }}
    h2 {{ font-size: 26px; }}
    h3 {{ font-size: 22px; }}
    p, .bullet-list li {{ font-size: 16px; }}
    .frame {{ padding: 24px; }}
  }}
</style>
</head>
<body>
<div class="container">
{frames_html}
  <div class="progress">
    {progress_dots}
  </div>
  <div class="controls">
    <button onclick="prevFrame()">上一帧</button>
    <button class="primary" onclick="togglePlay()" id="playBtn">自动播放</button>
    <button onclick="nextFrame()">下一帧</button>
  </div>
  <div class="info">{title} &middot; {width}&times;{height} &middot; 共 {total_frames} 帧 &middot; 总时长 {total_duration:.1f} 秒</div>
</div>
<script>
  const total = {total_frames};
  let current = 0;
  let playing = false;
  let timer = null;
  const durations = {durations_json};

  function showFrame(idx) {{
    document.querySelectorAll('.frame').forEach((el, i) => {{
      el.classList.toggle('active', i === idx);
    }});
    document.querySelectorAll('.progress-dot').forEach((el, i) => {{
      el.classList.toggle('active', i === idx);
    }});
    current = idx;
  }}
  function nextFrame() {{
    showFrame((current + 1) % total);
    if (playing) {{ clearTimeout(timer); scheduleNext(); }}
  }}
  function prevFrame() {{
    showFrame((current - 1 + total) % total);
    if (playing) {{ clearTimeout(timer); scheduleNext(); }}
  }}
  function scheduleNext() {{
    timer = setTimeout(() => {{ nextFrame(); }}, durations[current] * 1000);
  }}
  function togglePlay() {{
    playing = !playing;
    document.getElementById('playBtn').textContent = playing ? '暂停' : '自动播放';
    if (playing) {{ scheduleNext(); }} else {{ clearTimeout(timer); }}
  }}
  showFrame(0);
</script>
</body>
</html>
"""

# ---- v2 主题系统 + Anime.js 模板 ----

_THEME_CSS = """
/* ===== 主题变量系统（借鉴 DaisyUI + Astryx Design Token） ===== */
:root[data-theme="educational-blue"] {
  --ax-bg: linear-gradient(135deg, #1e3a5f 0%, #0f2744 100%);
  --ax-surface: rgba(255,255,255,0.08);
  --ax-surface-hover: rgba(255,255,255,0.12);
  --ax-primary: #4f46e5;
  --ax-secondary: #06b6d4;
  --ax-accent: #818cf8;
  --ax-text: #ffffff;
  --ax-text-secondary: rgba(255,255,255,0.75);
  --ax-text-muted: rgba(255,255,255,0.45);
  --ax-border: rgba(255,255,255,0.1);
  --ax-shadow: 0 20px 60px rgba(0,0,0,0.4);
}
:root[data-theme="neutral"] {
  --ax-bg: #f5f5f5;
  --ax-surface: #ffffff;
  --ax-surface-hover: #fafafa;
  --ax-primary: #374151;
  --ax-secondary: #6b7280;
  --ax-accent: #4b5563;
  --ax-text: #1f2937;
  --ax-text-secondary: #4b5563;
  --ax-text-muted: #9ca3af;
  --ax-border: rgba(0,0,0,0.08);
  --ax-shadow: 0 10px 40px rgba(0,0,0,0.08);
}
:root[data-theme="butter"] {
  --ax-bg: linear-gradient(135deg, #fef3c7 0%, #fde68a 100%);
  --ax-surface: rgba(255,255,255,0.65);
  --ax-surface-hover: rgba(255,255,255,0.8);
  --ax-primary: #92400e;
  --ax-secondary: #b45309;
  --ax-accent: #f59e0b;
  --ax-text: #78350f;
  --ax-text-secondary: rgba(120,53,15,0.8);
  --ax-text-muted: rgba(120,53,15,0.5);
  --ax-border: rgba(146,64,14,0.15);
  --ax-shadow: 0 16px 48px rgba(245,158,11,0.15);
}
:root[data-theme="matcha"] {
  --ax-bg: linear-gradient(135deg, #dcfce7 0%, #bbf7d0 100%);
  --ax-surface: rgba(255,255,255,0.6);
  --ax-surface-hover: rgba(255,255,255,0.75);
  --ax-primary: #166534;
  --ax-secondary: #15803d;
  --ax-accent: #22c55e;
  --ax-text: #14532d;
  --ax-text-secondary: rgba(20,83,45,0.8);
  --ax-text-muted: rgba(20,83,45,0.5);
  --ax-border: rgba(22,101,52,0.15);
  --ax-shadow: 0 16px 48px rgba(34,197,94,0.12);
}

/* ===== 基础重置 ===== */
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  background: #0a0a0a;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  min-height: 100vh;
  padding: 24px;
}

/* ===== 场景容器 ===== */
  .scene-wrap {
    width: __WIDTH__px;
    max-width: 100%;
    background: var(--ax-surface);
    border-radius: 16px;
    overflow: hidden;
    box-shadow: var(--ax-shadow);
  }
  .scene {
    width: __WIDTH__px;
    height: __HEIGHT__px;
    position: relative;
    overflow: hidden;
    background: var(--ax-bg);
  }

/* ===== 帧容器 ===== */
.frame {
  position: absolute;
  inset: 0;
  opacity: 0;
  pointer-events: none;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 48px;
  text-align: center;
}
.frame.active { opacity: 1; pointer-events: auto; }
.frame-bg {
  position: absolute;
  inset: 0;
  z-index: 0;
  background: var(--ax-bg);
}
.frame-content {
  position: relative;
  z-index: 1;
  width: 100%;
  color: var(--ax-text);
}
.frame-meta {
  position: absolute;
  inset: 16px 20px;
  z-index: 2;
  display: flex;
  justify-content: space-between;
  pointer-events: none;
  font-size: 11px;
  color: var(--ax-text-muted);
}

/* ===== DaisyUI 风格组件 ===== */
.ax-card {
  background: var(--ax-surface);
  border: 1px solid var(--ax-border);
  border-radius: 12px;
  padding: 28px 32px;
  max-width: 780px;
  margin: 0 auto;
  text-align: left;
}
.ax-badge {
  display: inline-flex;
  align-items: center;
  padding: 5px 14px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.03em;
  background: var(--ax-primary);
  color: #fff;
  margin-bottom: 16px;
  text-transform: uppercase;
}
.ax-badge-secondary {
  background: var(--ax-secondary);
}
.ax-heading {
  font-size: 44px;
  font-weight: 700;
  line-height: 1.15;
  letter-spacing: -0.02em;
  margin-bottom: 12px;
  color: var(--ax-text);
}
.ax-heading-2 { font-size: 34px; }
.ax-heading-3 { font-size: 26px; }
.ax-subtitle {
  font-size: 20px;
  color: var(--ax-text-secondary);
  margin-top: 6px;
  font-weight: 400;
}
.ax-body {
  font-size: 21px;
  line-height: 1.65;
  color: var(--ax-text-secondary);
  max-width: 720px;
  margin: 16px auto 0;
}
.ax-list {
  text-align: left;
  display: inline-block;
  margin-top: 20px;
  list-style: none;
}
.ax-list-item {
  font-size: 20px;
  line-height: 1.85;
  color: var(--ax-text-secondary);
  padding-left: 28px;
  position: relative;
}
.ax-list-item::before {
  content: "";
  position: absolute;
  left: 0;
  top: 11px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--ax-accent);
}
.ax-divider {
  width: 56px;
  height: 3px;
  background: linear-gradient(90deg, var(--ax-primary), var(--ax-secondary));
  margin: 20px auto;
  border-radius: 2px;
}

/* ===== 动画元素初始态 ===== */
.anim-element {
  opacity: 0;
  transform: translateY(24px);
}

/* ===== 布局变体 ===== */
.ax-layout-center { justify-content: center; }
.ax-layout-split {
  flex-direction: row;
  gap: 32px;
  text-align: left;
  padding: 48px 56px;
}
.ax-layout-cover {
  padding: 0;
}
.ax-layout-cover .frame-content {
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  padding: 48px;
  background: linear-gradient(to top, rgba(0,0,0,0.7), transparent);
}

/* ===== 控件区 ===== */
.controls-bar {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 12px;
  padding: 14px 16px 16px;
  background: var(--ax-surface);
  border-top: 1px solid var(--ax-border);
}
.controls-bar button {
  padding: 8px 20px;
  border: none;
  border-radius: 8px;
  background: var(--ax-surface-hover);
  color: var(--ax-text);
  font-size: 14px;
  cursor: pointer;
  transition: all 0.2s;
}
.controls-bar button:hover { background: var(--ax-primary); color: #fff; }
.controls-bar button.primary { background: var(--ax-primary); color: #fff; }
.progress-bar {
  display: flex;
  gap: 5px;
  justify-content: center;
  padding: 14px;
  background: var(--ax-surface);
}
.progress-pip {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--ax-border);
  cursor: pointer;
  transition: all 0.3s;
}
.progress-pip.active { background: var(--ax-primary); transform: scale(1.3); }
.info-bar {
  padding: 10px 16px;
  background: var(--ax-surface);
  border-top: 1px solid var(--ax-border);
  font-size: 12px;
  color: var(--ax-text-muted);
  text-align: center;
}

/* ===== 响应式 ===== */
@media (max-width: 600px) {
  .ax-heading { font-size: 30px; }
  .ax-heading-2 { font-size: 24px; }
  .ax-heading-3 { font-size: 20px; }
  .ax-body, .ax-list-item { font-size: 16px; }
  .frame { padding: 28px; }
}
"""

_SCENE_TEMPLATE_V2 = """<!DOCTYPE html>
<html lang="zh-CN" data-theme="{theme}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<script src="https://cdn.jsdelivr.net/npm/animejs@4/dist/bundles/anime.umd.min.js"></script>
<style>
{theme_css}
</style>
</head>
<body>
<div class="scene-wrap">
  <div class="scene" id="scene">
{frames_html}
  </div>
  <div class="progress-bar">
    {progress_dots}
  </div>
  <div class="controls-bar">
    <button onclick="prevFrame()">上一帧</button>
    <button class="primary" onclick="togglePlay()" id="playBtn">自动播放</button>
    <button onclick="nextFrame()">下一帧</button>
  </div>
  <div class="info-bar">{title} &middot; {width}&times;{height} &middot; 共 {total_frames} 帧 &middot; 总时长 {total_duration:.1f} 秒</div>
</div>
<script>
  const total = {total_frames};
  let current = 0;
  let playing = false;
  let timer = null;
  const durations = {durations_json};

  function showFrame(idx) {{
    document.querySelectorAll('.frame').forEach((el, i) => {{
      el.classList.toggle('active', i === idx);
    }});
    document.querySelectorAll('.progress-pip').forEach((el, i) => {{
      el.classList.toggle('active', i === idx);
    }});
    current = idx;
    // 同步 seek Anime.js timeline，让当前帧的入场动画显示到完成状态
    if (typeof timeline !== 'undefined') {{
      let seekTime = 0;
      for (let i = 0; i < idx; i++) {{
        seekTime += durations[i] * 1000;
      }}
      timeline.seek(seekTime + 300);
    }}
  }}
  function nextFrame() {{
    showFrame((current + 1) % total);
    if (playing) {{ clearTimeout(timer); scheduleNext(); }}
  }}
  function prevFrame() {{
    showFrame((current - 1 + total) % total);
    if (playing) {{ clearTimeout(timer); scheduleNext(); }}
  }}
  function scheduleNext() {{
    timer = setTimeout(() => {{ nextFrame(); }}, durations[current] * 1000);
  }}
  function togglePlay() {{
    playing = !playing;
    document.getElementById('playBtn').textContent = playing ? '暂停' : '自动播放';
    if (playing) {{ scheduleNext(); }} else {{ clearTimeout(timer); }}
  }}

  // ===== Anime.js timeline =====
  {animation_js}

  // 暴露给外部（Playwright 截图用）
  window.__animeTimeline = timeline;
  window.__totalFrames = total;
  window.__frameDurations = durations;

  showFrame(0);
</script>
</body>
</html>
"""


def _vault_path() -> Path:
    settings = AgentSettings()
    if not settings.tlb_vault_path:
        raise ValueError("vault path 未配置")
    return Path(settings.tlb_vault_path).resolve()


def _sanitize_filename(value: str) -> str:
    """将任意字符串转为合法文件名（不含路径特殊字符）。"""
    cleaned = _re.sub(r'[\\/:*?"<>|]+', "-", value).strip("- ")
    return (cleaned[:48] or "video-script").lower()


def _render_frame_html(frame: dict[str, Any], idx: int, total: int) -> str:
    """将单帧结构化数据渲染为 HTML（v1 兼容模式）。"""
    bg = html.escape(frame.get("background_color", "#000000"))
    text_color = html.escape(frame.get("text_color", "#ffffff"))
    duration = float(frame.get("duration", 3))
    transition = html.escape(frame.get("transition", "fade"))

    raw_html = frame.get("html", "")
    if raw_html:
        content = raw_html
    else:
        parts: list[str] = []

        badge = frame.get("badge", "")
        if badge:
            parts.append(f'<div class="badge">{html.escape(badge)}</div>')

        title_text = frame.get("title", "")
        if title_text:
            level = frame.get("title_level", "h1")
            parts.append(f'<{level}>{html.escape(title_text)}</{level}>')

        subtitle = frame.get("subtitle", "")
        if subtitle:
            parts.append(f'<div class="subtitle">{html.escape(subtitle)}</div>')

        body = frame.get("text", "")
        if body:
            body_html = html.escape(body)
            body_html = body_html.replace("**", "</strong>", 1).replace("**", "<strong>", 1)
            body_html = body_html.replace("\n", "<br>")
            parts.append(f'<p>{body_html}</p>')

        bullets = frame.get("bullets", [])
        if bullets:
            li_html = "".join(f'<li>{html.escape(b)}</li>' for b in bullets)
            parts.append(f'<ul class="bullet-list">{li_html}</ul>')

        if frame.get("divider"):
            parts.append('<div class="divider"></div>')

        content = "\n".join(parts)

    transition_style = ""
    if transition == "slide":
        transition_style = "animation: slideIn 0.5s ease;"
    elif transition == "zoom":
        transition_style = "animation: zoomIn 0.5s ease;"

    return textwrap.dedent(f"""\
    <div class="frame {'active' if idx == 0 else ''}" data-idx="{idx}">
      <div class="frame-bg" style="background: {bg};"></div>
      <div class="frame-content" style="color: {text_color}; {transition_style}">
        {content}
      </div>
      <div class="frame-index">{idx + 1} / {total}</div>
      <div class="frame-duration">{duration:.1f}s</div>
    </div>
    """)


def _render_frame_html_v2(frame: dict[str, Any], idx: int, total: int) -> str:
    """将单帧结构化数据渲染为 v2 HTML（含动画标记）。"""
    design = frame.get("design") or {}
    theme = design.get("theme", "educational-blue")
    layout = design.get("layout", "center")
    duration = float(frame.get("duration", 3))

    raw_html = frame.get("html", "")
    if raw_html:
        content = raw_html
    else:
        parts: list[str] = []
        anim_delay = 0

        badge = frame.get("badge", "")
        if badge:
            parts.append(
                f'<div class="ax-badge anim-element" data-anim-delay="{anim_delay}">{html.escape(badge)}</div>'
            )
            anim_delay += 80

        title_text = frame.get("title", "")
        if title_text:
            level = frame.get("title_level", "h1")
            size_class = {"h1": "", "h2": "ax-heading-2", "h3": "ax-heading-3"}.get(level, "")
            parts.append(
                f'<{level} class="ax-heading {size_class} anim-element" data-anim-delay="{anim_delay}">{html.escape(title_text)}</{level}>'
            )
            anim_delay += 100

        subtitle = frame.get("subtitle", "")
        if subtitle:
            parts.append(
                f'<div class="ax-subtitle anim-element" data-anim-delay="{anim_delay}">{html.escape(subtitle)}</div>'
            )
            anim_delay += 80

        body = frame.get("text", "")
        if body:
            body_html = html.escape(body)
            body_html = body_html.replace("**", "</strong>", 1).replace("**", "<strong>", 1)
            body_html = body_html.replace("\n", "<br>")
            parts.append(
                f'<p class="ax-body anim-element" data-anim-delay="{anim_delay}">{body_html}</p>'
            )
            anim_delay += 80

        bullets = frame.get("bullets", [])
        if bullets:
            li_html = "".join(
                f'<li class="ax-list-item anim-element" data-anim-delay="{anim_delay + i * 60}">{html.escape(b)}</li>'
                for i, b in enumerate(bullets)
            )
            parts.append(f'<ul class="ax-list">{li_html}</ul>')
            anim_delay += len(bullets) * 60 + 40

        if frame.get("divider"):
            parts.append(f'<div class="ax-divider anim-element" data-anim-delay="{anim_delay}"></div>')

        content = "\n".join(parts)

    # 卡片包装（可选）
    if design.get("card", False):
        content = f'<div class="ax-card anim-element" data-anim-delay="0">\n{content}\n</div>'

    layout_class = f"ax-layout-{layout}"

    return textwrap.dedent(f"""\
    <div class="frame {'active' if idx == 0 else ''}" data-idx="{idx}">
      <div class="frame-bg"></div>
      <div class="frame-content {layout_class}">
        {content}
      </div>
      <div class="frame-meta">
        <span>{idx + 1} / {total}</span>
        <span>{duration:.1f}s</span>
      </div>
    </div>
    """)


def _build_animation_js(frames: list[dict]) -> str:
    """生成 Anime.js timeline 初始化代码。"""
    lines = [
        "const timeline = anime.createTimeline({ autoplay: false });",
        "let cumulativeTime = 0;",
        "const frameDurations = " + json.dumps([float(f.get("duration", 3)) for f in frames]) + ";",
        "",
        "// 为每帧的元素添加 stagger 入场动画",
        "document.querySelectorAll('.frame').forEach((frame, i) => {",
        "  const frameStart = cumulativeTime;",
        "  const elements = frame.querySelectorAll('.anim-element');",
        "  elements.forEach((el) => {",
        "    const delay = parseInt(el.dataset.animDelay || '0');",
        "    timeline.add(el, {",
        "      opacity: [0, 1],",
        "      translateY: [24, 0],",
        "      duration: 600,",
        "      easing: 'easeOutExpo'",
        "    }, frameStart + delay);",
        "  });",
        "  cumulativeTime += frameDurations[i] * 1000;",
        "});",
    ]
    return "\n  ".join(lines)


def _build_preview_html(title: str, frames: list[dict], width: int, height: int, version: str = "1.0") -> str:
    """构建完整的预览 HTML 文件。自动根据 version 选择模板。"""
    total = len(frames)
    total_duration = sum(float(f.get("duration", 3)) for f in frames)
    durations = [float(f.get("duration", 3)) for f in frames]

    if version == "2.0":
        # v2: 使用主题系统 + Anime.js
        theme = "educational-blue"
        if frames and frames[0].get("design"):
            theme = frames[0]["design"].get("theme", "educational-blue")

        frames_html = "\n".join(_render_frame_html_v2(f, i, total) for i, f in enumerate(frames))
        progress_dots = "\n".join(
            f'<div class="progress-pip {"active" if i == 0 else ""}"></div>'
            for i in range(total)
        )
        animation_js = _build_animation_js(frames)
        theme_css = _THEME_CSS.replace("__WIDTH__", str(width)).replace("__HEIGHT__", str(height))

        return _SCENE_TEMPLATE_V2.format(
            title=html.escape(title),
            theme=theme,
            width=width,
            height=height,
            total_frames=total,
            total_duration=total_duration,
            frames_html=frames_html,
            progress_dots=progress_dots,
            durations_json=json.dumps(durations),
            animation_js=animation_js,
            theme_css=theme_css,
        )
    else:
        # v1: 经典硬切模板
        frames_html = "\n".join(_render_frame_html(f, i, total) for i, f in enumerate(frames))
        progress_dots = "\n".join(
            f'<div class="progress-dot {"active" if i == 0 else ""}"></div>'
            for i in range(total)
        )

        return _SCENE_TEMPLATE.format(
            title=html.escape(title),
            width=width,
            height=height,
            total_frames=total,
            total_duration=total_duration,
            frames_html=frames_html,
            progress_dots=progress_dots,
            durations_json=json.dumps(durations),
        )


def _render_to_mp4(
    script_dir: Path,
    frames: list[dict],
    width: int,
    height: int,
) -> tuple[Path | None, str]:
    """用 Playwright 逐帧截图 + ffmpeg 合成 MP4。

    支持双模式：
    - Seek 模式：检测到 window.__animeTimeline 时使用 timeline.seek() 精确控制动画状态
    - 硬切模式：传统 showFrame() 切换（向后兼容）

    Returns:
        (mp4_path, diagnostic_log): mp4_path 为 None 时 diagnostic_log 包含错误详情。
    """
    logs: list[str] = []

    # 1. 检查 ffmpeg
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        logs.append("❌ ffmpeg 未找到。请安装：macOS `brew install ffmpeg`，Ubuntu `sudo apt install ffmpeg`")
        return None, "\n".join(logs)
    logs.append(f"✅ ffmpeg: {ffmpeg_path}")

    # 2. 检查 Playwright
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        logs.append(f"❌ Playwright 未安装: {e}")
        logs.append("   请运行: pip install playwright && playwright install chromium")
        return None, "\n".join(logs)
    logs.append("✅ Playwright 已安装")

    preview_path = script_dir / "preview.html"
    if not preview_path.exists():
        logs.append(f"❌ 预览 HTML 不存在: {preview_path}")
        return None, "\n".join(logs)

    frame_images: list[tuple[Path, float]] = []

    # 3. Playwright 截图
    try:
        with sync_playwright() as pw:
            logs.append("🚀 启动 Chromium...")
            browser = pw.chromium.launch(
                args=[
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-background-timer-throttling",
                    "--disable-backgrounding-occluded-windows",
                    "--disable-renderer-backgrounding",
                ]
            )
            page = browser.new_page(viewport={"width": width, "height": height})

            logs.append(f"📄 加载预览页: {preview_path}")
            page.goto(f"file://{preview_path}")

            # 等待 .frame 出现，超时 10 秒
            try:
                page.wait_for_selector(".frame", timeout=10000)
                logs.append("✅ 预览页加载成功，发现 .frame 元素")
            except Exception as e:
                logs.append(f"❌ 等待 .frame 超时: {e}")
                browser.close()
                return None, "\n".join(logs)

            # 检测渲染模式（仅用于日志，截图策略统一使用纯 CSS 强制可见）
            has_timeline = page.evaluate("() => typeof window.__animeTimeline !== 'undefined'")
            has_showframe = page.evaluate("() => typeof showFrame === 'function'")

            if has_timeline:
                logs.append("🎬 检测到 Anime.js timeline（截图时将绕过，使用 CSS 强制可见）")
            elif has_showframe:
                logs.append("🎬 检测到 showFrame（截图时将绕过，使用 CSS 强制可见）")
            else:
                logs.append("⚠️ 无动画控制函数，使用 CSS 强制可见模式截图")

            total = len(frames)

            for i, frame in enumerate(frames):
                duration = float(frame.get("duration", 3))

                # === 纯 CSS 强制可见模式 ===
                # 完全绕过 anime.js / showFrame，通过直接操作 DOM 让元素可见
                # 避免 anime.js seek() 在 headless Chromium 下卡住的问题
                page.evaluate(f"""
                    (function() {{
                        // 1. 关闭所有帧
                        document.querySelectorAll('.frame').forEach(function(el) {{
                            el.classList.remove('active');
                            el.style.opacity = '0';
                            el.style.pointerEvents = 'none';
                        }});
                        
                        // 2. 激活目标帧
                        var target = document.querySelector('.frame[data-idx="{i}"]');
                        if (target) {{
                            target.classList.add('active');
                            target.style.opacity = '1';
                            target.style.pointerEvents = 'auto';
                            target.style.display = 'flex';
                            
                            // 3. 让所有动画元素完全可见
                            target.querySelectorAll('.anim-element').forEach(function(el) {{
                                el.style.opacity = '1';
                                el.style.transform = 'none';
                                el.style.filter = 'none';
                                el.style.visibility = 'visible';
                            }});
                            
                            // 4. 确保所有文字/列表/容器也可见
                            target.querySelectorAll('h1, h2, h3, p, div, span, li, ul, ol, .ax-badge, .ax-subtitle, .ax-body, .ax-list, .ax-list-item, .ax-heading, .ax-card').forEach(function(el) {{
                                el.style.opacity = '1';
                                el.style.transform = 'none';
                                el.style.visibility = 'visible';
                            }});
                        }}
                        
                        // 5. 更新进度指示器
                        document.querySelectorAll('.progress-pip, .progress-dot').forEach(function(el, idx) {{
                            el.classList.toggle('active', idx === {i});
                        }});
                    }})();
                """)
                page.wait_for_timeout(50)  # 给浏览器一帧时间完成渲染

                img_path = script_dir / f"frame_{i:03d}.png"
                try:
                    page.screenshot(path=str(img_path), full_page=False, timeout=15000)
                    frame_images.append((img_path, duration))
                except Exception as e:
                    logs.append(f"❌ 截图 frame_{i:03d} 失败: {e}")
                    browser.close()
                    return None, "\n".join(logs)

                if (i + 1) % 5 == 0 or i == total - 1:
                    logs.append(f"📸 截图进度: {i + 1}/{total}")


            browser.close()
            logs.append(f"✅ 截图完成: {len(frame_images)} 张")

    except Exception as e:
        logs.append(f"❌ Playwright 渲染失败: {e}")
        import traceback
        logs.append(traceback.format_exc())
        return None, "\n".join(logs)

    # 4. ffmpeg 合成
    concat_lines: list[str] = []
    for img_path, duration in frame_images:
        # 使用相对于 concat.txt 的路径
        concat_lines.append(f"file '{img_path.name}'")
        concat_lines.append(f"duration {duration}")
    if frame_images:
        last_img = frame_images[-1][0].name
        concat_lines.append(f"file '{last_img}'")

    concat_file = script_dir / "concat.txt"
    concat_file.write_text("\n".join(concat_lines), encoding="utf-8")
    logs.append(f"📝 生成 concat 文件: {concat_file}")

    mp4_path = script_dir / "video.mp4"
    cmd = [
        ffmpeg_path,
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-vsync", "vfr",
        "-pix_fmt", "yuv420p",
        "-c:v", "libx264",
        "-crf", "23",
        "-movflags", "+faststart",
        "-y",
        str(mp4_path),
    ]

    logs.append(f"🎬 执行 ffmpeg: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)

    # 清理
    concat_file.unlink(missing_ok=True)
    for img_path, _ in frame_images:
        img_path.unlink(missing_ok=True)

    if result.returncode != 0:
        logs.append(f"❌ ffmpeg 合成失败 (code {result.returncode}):")
        logs.append(result.stderr[:2000])
        return None, "\n".join(logs)

    if not mp4_path.exists():
        logs.append("❌ ffmpeg 返回成功但 MP4 文件未生成")
        return None, "\n".join(logs)

    file_size = mp4_path.stat().st_size
    logs.append(f"✅ MP4 生成成功: {mp4_path.name} ({file_size / 1024 / 1024:.2f} MB)")

    return mp4_path, "\n".join(logs)


def _render_mp4_in_background(
    script_dir: Path,
    frames: list[dict],
    width: int,
    height: int,
) -> None:
    """在后台线程中渲染 MP4，完成后将日志写入 script_dir/render.log。"""
    try:
        mp4_path, render_logs = _render_to_mp4(script_dir, frames, width, height)
        log_path = script_dir / "render.log"
        log_path.write_text(render_logs, encoding="utf-8")
    except Exception as exc:
        import traceback
        log_path = script_dir / "render.log"
        log_path.write_text(
            f"后台渲染异常: {exc}\n{traceback.format_exc()}",
            encoding="utf-8",
        )


def _save_script_files(
    title: str,
    script_data: dict[str, Any],
    preview_html: str,
    frames: list[dict],
    width: int,
    height: int,
    folder: str = "",
) -> dict[str, str]:
    """保存脚本 JSON、预览 HTML，并启动后台线程渲染 MP4。

    返回 {script_path, preview_path, video_path, absolute_dir, relative_dir, render_logs}。
    video_path 若为空表示 MP4 正在后台渲染，稍后刷新查看。
    """
    from tlb_agent.core.paths import project_dir

    script_id = f"{_sanitize_filename(title)}-{int(time.time())}"
    script_dir = project_dir() / "video-scripts" / script_id
    script_dir.mkdir(parents=True, exist_ok=True)

    # 保存 JSON 脚本
    script_path = script_dir / "script.json"
    script_path.write_text(
        json.dumps(script_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 保存 HTML 预览
    preview_path = script_dir / "preview.html"
    preview_path.write_text(preview_html, encoding="utf-8")

    # 启动后台线程渲染 MP4（避免阻塞 Agent SSE 回复）
    thread = threading.Thread(
        target=_render_mp4_in_background,
        args=(script_dir, frames, width, height),
        daemon=True,
    )
    thread.start()

    # 计算相对路径（用于 Markdown 引用）
    rel_dir = f".trilobite/video-scripts/{script_id}"
    rel_script = f"{rel_dir}/script.json"
    rel_preview = f"{rel_dir}/preview.html"
    # 后台渲染中，video_path 暂时留空，前端稍后刷新获取
    rel_video = ""

    return {
        "script_path": str(rel_script),
        "preview_path": str(rel_preview),
        "video_path": str(rel_video),
        "absolute_dir": str(script_dir),
        "relative_dir": rel_dir,
        "render_logs": "MP4 正在后台渲染中，稍后刷新查看。",
    }


@tool
def generate_video_script(
    title: str,
    frames: list[dict],
    width: int = 1024,
    height: int = 768,
    folder: str = "",
) -> str:
    """生成程序化视频脚本并保存到 vault，如果系统有 ffmpeg 还会渲染为 MP4。

    适用场景：
    - 教学/知识讲解视频（文字+图示分帧呈现）
    - 产品演示/功能介绍（分步骤展示）
    - 数据报告可视化（图表+解读文字）
    - 文字动画/字幕视频（纯文本动态呈现）

    不适用于：真实画面拍摄、AI 生成影像、需要人物出镜的内容。

    Args:
        title: 视频标题（用于命名文件和首帧默认标题）
        frames: 帧序列，每帧是一个 dict：
            - title (str): 本帧主标题
            - subtitle (str): 副标题
            - text (str): 正文文本（支持换行和 **加粗**）
            - bullets (list[str]): 要点列表
            - badge (str): 顶部标签（如"步骤 1"）
            - divider (bool): 是否显示分隔线
            - background_color (str): 背景色（v1 兼容，v2 下被 theme 覆盖）
            - text_color (str): 文字色（v1 兼容，v2 下被 theme 覆盖）
            - duration (float): 本帧持续时间（秒），默认 3.0
            - transition (str): 过渡效果，可选 fade/slide/zoom（仅 v1）
            - html (str): 可选，提供原始 HTML 覆盖默认渲染
            - design (dict): v2 设计配置（提供此字段自动启用 v2 模板）：
                - theme (str): 主题，可选 educational-blue / neutral / butter / matcha，默认 educational-blue
                - layout (str): 布局，可选 center / split / cover，默认 center
                - card (bool): 是否用卡片包裹内容，默认 false
            - animation (dict): v2 动画配置（预留，当前自动生成为每帧元素 stagger 入场）
        width: 视频宽度，默认 1024（4:3 横屏）
        height: 视频高度，默认 768（4:3 横屏）
        folder: 关联的笔记文件夹（用于路径计算，不影响实际保存位置）

    Returns:
        包含 script_path、preview_path、video_path、markdown_snippet 的 JSON。
        视频脚本和预览 HTML 会立即生成；MP4 在后台线程中渲染，不会阻塞对话。
        稍后刷新脚本目录可查看 video.mp4（如 ffmpeg 可用）或 render.log（排查失败原因）。
        markdown_snippet 里的 :::video 围栏在对话回复和笔记 Markdown 预览中都会渲染成
        内联播放器；MP4 还没渲染完时显示占位，落地后自动可播（REQ-341/342）。
    """
    try:
        if not frames:
            return "视频脚本生成失败：frames 不能为空"

        if len(frames) > 50:
            return "视频脚本生成失败：帧数过多（最多 50 帧），请精简内容或拆分为多个视频"

        total_duration = sum(float(f.get("duration", 3)) for f in frames)

        # 自动检测版本：有 design/animation 字段时用 v2
        is_v2 = any(f.get("design") or f.get("animation") for f in frames)
        version = "2.0" if is_v2 else "1.0"

        script_data = {
            "version": version,
            "created_at": datetime.now().isoformat(),
            "title": title,
            "width": width,
            "height": height,
            "total_frames": len(frames),
            "total_duration": total_duration,
            "fps": 30,
            "frames": frames,
        }

        preview_html = _build_preview_html(title, frames, width, height, version=version)
        saved = _save_script_files(title, script_data, preview_html, frames, width, height, folder)

        # 构建 Markdown 引用（MP4 后台渲染中，提供预览 HTML）
        # 使用 :::video 围栏格式，便于前端 BlockNote VideoBlock 识别
        video_json = json.dumps({
            "src": f"{saved['relative_dir']}/video.mp4",
            "width": width,
            "height": height,
            "caption": f"程序化视频 · {len(frames)} 帧 · {total_duration:.1f} 秒",
        }, ensure_ascii=False)
        snippet = (
            f"## 📹 {title}\n\n"
            f"> 程序化视频 · {len(frames)} 帧 · {total_duration:.1f} 秒\n\n"
            f":::video\n"
            f"{video_json}\n"
            f":::\n\n"
            f"> 💡 提示：视频脚本已保存，预览 HTML 可立即查看。"
            f"MP4 正在后台渲染（通常需要 {len(frames) * 0.5:.0f}~{len(frames) * 2:.0f} 秒），"
            f"渲染完成后视频会自动出现在这里。若渲染失败请查看脚本目录中的 `render.log`。\n\n"
            f"---\n"
        )

        result = {
            "title": title,
            "width": width,
            "height": height,
            "frames_count": len(frames),
            "total_duration": total_duration,
            "script_path": saved["script_path"],
            "preview_path": saved["preview_path"],
            "video_path": f"{saved['relative_dir']}/video.mp4",
            "markdown_snippet": snippet,
        }
        return (
            "视频脚本已生成并保存。请使用返回值中的 markdown_snippet 插入笔记：\n"
            + json.dumps(result, ensure_ascii=False)
        )
    except Exception as exc:
        return f"视频脚本生成失败：{exc}"
