"""跨平台设备捕获工具：屏幕截图（带智能体窗口避让）、摄像头快照与视觉多模态分析。"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from datetime import datetime
import os
from pathlib import Path
import shutil
import sys

from langchain_core.tools import tool

from inknote_agent.core import host_client
from inknote_agent.tools.files import _vault
from inknote_agent.tools.vision import read_image


# ── 1. 窗口可见性与避让控制 ──

async def set_window_visibility(visible: bool) -> bool:
    """控制 Trilobite 宿主主窗口的显示与隐藏。

    优先通过 Rust Host API 发送请求；在非 Host 环境下（如独立运行测试或 macOS 脚本），
    降级调用系统脚本。
    """
    try:
        res = host_client.set_app_window_visibility(visible)
        if isinstance(res, dict) and res.get("ok"):
            return True
    except Exception:
        pass

    # macOS 降级：通过 osascript 控制当前应用或 Trilobite 窗口
    if sys.platform == "darwin":
        val = "true" if visible else "false"
        script = f'''
        tell application "System Events"
            set visible of (every process whose name contains "Trilobite") to {val}
        end tell
        '''
        try:
            proc = await asyncio.create_subprocess_exec(
                "osascript", "-e", script,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=1.0)
            return True
        except Exception:
            pass

    return False


# ── 2. 跨平台屏幕捕获驱动抽象 ──

class ScreenCaptureBackend(ABC):
    @abstractmethod
    async def capture(self, output_path: Path) -> Path:
        """捕获屏幕并保存至 output_path。"""
        pass


class MacOSScreenCapture(ScreenCaptureBackend):
    async def capture(self, output_path: Path) -> Path:
        # -x: 静音，-C: 捕获鼠标指针（保留用户焦点位置）
        proc = await asyncio.create_subprocess_exec(
            "screencapture", "-x", "-C", str(output_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0 or not output_path.exists():
            err_msg = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"macOS 屏幕截图失败 (code {proc.returncode}): {err_msg or '请检查「系统设置 → 隐私与安全性 → 屏幕录制」是否已授权'}"
            )
        return output_path


class WindowsScreenCapture(ScreenCaptureBackend):
    async def capture(self, output_path: Path) -> Path:
        try:
            from PIL import ImageGrab
            loop = asyncio.get_running_loop()
            img = await loop.run_in_executor(None, lambda: ImageGrab.grab(all_screens=True))
            await loop.run_in_executor(None, lambda: img.save(output_path, "PNG"))
            return output_path
        except ImportError:
            raise RuntimeError("Windows 环境需要安装 Pillow 库以支持屏幕截图")
        except Exception as e:
            raise RuntimeError(f"Windows 屏幕截图失败: {e}")


class LinuxScreenCapture(ScreenCaptureBackend):
    async def capture(self, output_path: Path) -> Path:
        is_wayland = "wayland" in os.environ.get("XDG_SESSION_TYPE", "").lower()
        if is_wayland and shutil.which("grim"):
            cmd = ["grim", str(output_path)]
        elif shutil.which("scrot"):
            cmd = ["scrot", str(output_path)]
        elif shutil.which("import"):
            cmd = ["import", "-window", "root", str(output_path)]
        else:
            try:
                from PIL import ImageGrab
                loop = asyncio.get_running_loop()
                img = await loop.run_in_executor(None, ImageGrab.grab)
                await loop.run_in_executor(None, lambda: img.save(output_path, "PNG"))
                return output_path
            except Exception:
                raise RuntimeError("Linux 截图工具未就绪（请安装 grim 或 scrot，或在 X11 下安装 Pillow）")

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0 or not output_path.exists():
            err_msg = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Linux 截图命令执行失败: {err_msg}")
        return output_path


def get_screen_backend() -> ScreenCaptureBackend:
    if sys.platform == "darwin":
        return MacOSScreenCapture()
    elif sys.platform == "win32":
        return WindowsScreenCapture()
    elif sys.platform.startswith("linux"):
        return LinuxScreenCapture()
    return WindowsScreenCapture()


def _get_capture_dir() -> Path:
    try:
        vault = _vault()
        cache_dir = vault / ".trilobite" / "cache" / "captures"
    except Exception:
        cache_dir = Path.home() / ".trilobite" / "cache" / "captures"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


# ── 3. 智能体工具暴露 ──

async def _do_screen_capture(target: str = "desktop") -> Path:
    is_desktop = target.lower().strip() != "app"
    capture_dir = _get_capture_dir()
    filename = f"screen_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:19]}.png"
    output_path = capture_dir / filename

    if is_desktop:
        # 避让逻辑：短暂隐藏智能体窗口
        await set_window_visibility(False)
        # 等待 250ms 让操作系统合成器消除窗口
        await asyncio.sleep(0.25)
        try:
            backend = get_screen_backend()
            await backend.capture(output_path)
        finally:
            # 无论截图成功与否，恢复窗口
            await set_window_visibility(True)
    else:
        # 直接截屏，保留自身窗口
        backend = get_screen_backend()
        await backend.capture(output_path)

    return output_path


def _run_coroutine_sync(coro):
    import concurrent.futures
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


async def _async_capture_screen(target: str = "desktop") -> str:
    try:
        out_path = await _do_screen_capture(target=target)
        return f"屏幕截图已保存: {out_path.as_posix()}"
    except Exception as e:
        return f"屏幕截图失败: {e}"


def _sync_capture_screen(target: str = "desktop") -> str:
    return _run_coroutine_sync(_async_capture_screen(target=target))


from langchain_core.tools import StructuredTool

capture_screen = StructuredTool.from_function(
    func=_sync_capture_screen,
    coroutine=_async_capture_screen,
    name="capture_screen",
    description="截取设备当前屏幕画面并保存为图片文件。\n\ntarget:\n  - \"desktop\": （默认）用于查看外部桌面、IDE、终端、浏览器或其他应用。自动将智能体窗口短暂隐藏避让后再截屏。\n  - \"app\": 用于查看智能体自身软件界面，不隐藏当前窗口。",
)


async def _async_inspect_screen(
    prompt: str = "请详细分析当前屏幕上的活动窗口、文字、代码或报错信息。",
    target: str = "desktop",
) -> str:
    try:
        out_path = await _do_screen_capture(target=target)
    except Exception as e:
        return f"屏幕截图失败: {e}"

    clean_prompt = prompt.strip() if prompt and prompt.strip() else "请详细分析当前屏幕上的活动窗口、文字、代码或报错信息。"
    return await read_image.ainvoke({
        "path": str(out_path),
        "prompt": clean_prompt,
    })


def _sync_inspect_screen(
    prompt: str = "请详细分析当前屏幕上的活动窗口、文字、代码或报错信息。",
    target: str = "desktop",
) -> str:
    return _run_coroutine_sync(_async_inspect_screen(prompt=prompt, target=target))


inspect_screen = StructuredTool.from_function(
    func=_sync_inspect_screen,
    coroutine=_async_inspect_screen,
    name="inspect_screen",
    description="截取设备屏幕画面，并自动使用 Vision 视觉模型进行多模态内容识别与分析。\n\nprompt: 指定希望视觉模型重点观察或提取的内容（例如“提取终端里的报错日志”、“检查右侧网页布局”）。\ntarget:\n  - \"desktop\": （默认）用于查看外部桌面、IDE、终端、浏览器或其他应用。自动将智能体窗口短暂隐藏避让后再截屏。\n  - \"app\": 用于查看智能体自身软件界面，不隐藏当前窗口。",
)
