"""跨平台设备捕获工具：屏幕截图（带智能体窗口避让）、摄像头快照与视觉多模态分析。"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from datetime import datetime
import os
from pathlib import Path
import shutil
import re
import subprocess
import sys

from langchain_core.tools import tool

from tlb_agent.core import host_client
from tlb_agent.core.paths import data_root
from tlb_agent.tools.vision import read_image
from tlb_agent.tools.judge_image import judge_image_file
from tlb_agent.tools.shell_runtime import _decode_output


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


# ── 3. 跨平台摄像头捕获驱动抽象 ──

async def _try_cv2_capture(output_path: Path, device_index: int) -> bool:
    """尝试使用 OpenCV (cv2) 捕获摄像头单帧。"""
    try:
        import cv2  # type: ignore
        loop = asyncio.get_running_loop()

        def _read():
            cap = cv2.VideoCapture(device_index)
            if not cap.isOpened():
                return False
            # 丢弃前几帧以允许摄像头完成自动曝光/白平衡调整
            for _ in range(5):
                ret, frame = cap.read()
            if not ret or frame is None:
                cap.release()
                return False
            cv2.imwrite(str(output_path), frame)
            cap.release()
            return output_path.exists()

        return await loop.run_in_executor(None, _read)
    except Exception:
        return False


class CameraCaptureBackend(ABC):
    @abstractmethod
    async def capture(self, output_path: Path, device_index: int = 0) -> Path:
        """捕获指定摄像头的单帧画面并保存至 output_path。"""
        pass


class MacOSCameraCapture(CameraCaptureBackend):
    async def capture(self, output_path: Path, device_index: int = 0) -> Path:
        # 1. 优先尝试 ffmpeg（结合 macOS AVFoundation 原生驱动）
        if shutil.which("ffmpeg"):
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
                "-f", "avfoundation",
                "-framerate", "30",
                "-video_size", "1280x720",
                "-i", str(device_index),
                "-frames:v", "1",
                "-update", "1",
                str(output_path),
            ]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
            if proc.returncode == 0 and output_path.exists():
                return output_path
            err_msg = stderr.decode("utf-8", errors="replace").strip()
            if "Permission" in err_msg or "denied" in err_msg.lower():
                raise RuntimeError(
                    f"macOS 摄像头权限不足: {err_msg}。请在「系统设置 → 隐私与安全性 → 摄像头」中允许访问。"
                )

        # 2. 尝试 imagesnap (brew install imagesnap)
        if shutil.which("imagesnap"):
            cmd = ["imagesnap", "-w", "1.0", str(output_path)]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
            if proc.returncode == 0 and output_path.exists():
                return output_path

        # 3. 尝试 Python cv2
        if await _try_cv2_capture(output_path, device_index):
            return output_path

        raise RuntimeError(
            "macOS 摄像头捕获工具未就绪。请确认系统已安装 ffmpeg 或 imagesnap（可通过 brew install ffmpeg 安装），"
            "并检查「系统设置 → 隐私与安全性 → 摄像头」权限已开启。"
        )


class LinuxCameraCapture(CameraCaptureBackend):
    async def capture(self, output_path: Path, device_index: int = 0) -> Path:
        dev_path = f"/dev/video{device_index}"

        # 1. 尝试 ffmpeg (v4l2)
        if shutil.which("ffmpeg"):
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
                "-f", "v4l2",
                "-framerate", "30",
                "-video_size", "1280x720",
                "-i", dev_path,
                "-frames:v", "1",
                "-update", "1",
                str(output_path),
            ]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
            if proc.returncode == 0 and output_path.exists():
                return output_path

        # 2. 尝试 fswebcam (sudo apt install fswebcam)
        if shutil.which("fswebcam"):
            cmd = ["fswebcam", "-d", dev_path, "-r", "1280x720", "--no-banner", str(output_path)]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
            if proc.returncode == 0 and output_path.exists():
                return output_path

        # 3. 尝试 cv2
        if await _try_cv2_capture(output_path, device_index):
            return output_path

        raise RuntimeError(
            f"Linux 摄像头捕获工具未就绪或未找到设备「{dev_path}」。"
            "请安装 ffmpeg 或 fswebcam（例如 sudo apt install ffmpeg 或 sudo apt install fswebcam），"
            "并确认当前用户对 /dev/video* 具有访问权限（如加入 video 用户组）。"
        )


async def _dshow_command(argv: list[str], timeout: int = 12) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    reader = asyncio.create_task(proc.communicate())
    try:
        raw, _ = await asyncio.wait_for(asyncio.shield(reader), timeout=timeout)
        return proc.returncode, _decode_output(raw)[0]
    except asyncio.TimeoutError as exc:
        raise RuntimeError(f"Windows 摄像头命令超时（{timeout}s），检查设备占用/相机权限。") from exc
    finally:
        if proc.returncode is None:
            proc.kill()
        await asyncio.wait_for(proc.wait(), timeout=5)
        await asyncio.wait_for(asyncio.shield(reader), timeout=5)


async def _dshow_video_devices(ffmpeg: str) -> list[str]:
    # Listing is written to stderr; dummy input normally exits nonzero.
    _, output = await _dshow_command([ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"])
    names = re.findall(r'"([^"\r\n]+)"\s+\(video\)', output)
    if not names:
        raise RuntimeError("Windows 未枚举到 DirectShow 摄像头，检查 ffmpeg dshow 支持/设备/相机权限。\n" + output[-2000:])
    return names


class WindowsCameraCapture(CameraCaptureBackend):
    async def capture(self, output_path: Path, device_index: int = 0) -> Path:
        # 1. 优先尝试 cv2
        if await _try_cv2_capture(output_path, device_index):
            return output_path

        # 2. DirectShow requires an enumerated name, not an integer index.
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            names = await _dshow_video_devices(ffmpeg)
            if device_index < 0 or device_index >= len(names):
                raise RuntimeError(f"摄像头序号 {device_index} 超出范围，可用设备：{names}")
            cmd = [
                ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
                "-f", "dshow",
                "-i", f"video={names[device_index]}",
                "-frames:v", "1",
                "-update", "1",
                str(output_path),
            ]
            code, output = await _dshow_command(cmd)
            if code == 0 and output_path.exists():
                return output_path
            raise RuntimeError(f"Windows 摄像头采集失败（设备 {names[device_index]!r}, code {code}），检查设备占用/相机权限：{output[-2000:]}")

        raise RuntimeError(
            "Windows 摄像头捕获工具未就绪。推荐安装 ffmpeg 并加入 PATH 环境变量，"
            "或在 Python 环境中安装 opencv-python，并确保系统「设置 → 隐私和安全性 → 相机」已允许应用访问。"
        )


def get_camera_backend() -> CameraCaptureBackend:
    if sys.platform == "darwin":
        return MacOSCameraCapture()
    elif sys.platform == "win32":
        return WindowsCameraCapture()
    elif sys.platform.startswith("linux"):
        return LinuxCameraCapture()
    return MacOSCameraCapture()


def _get_capture_dir() -> Path:
    cache_dir = data_root() / "cache" / "captures"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


# ── 3. 智能体工具暴露 ──

class ScreenObservationError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _screen_sample(path: Path) -> bytes:
    """Reject empty captures locally, before paying for visual inference."""
    from PIL import Image

    with Image.open(path) as image:
        rgba = image.convert("RGBA")
        if rgba.getchannel("A").getextrema()[1] == 0:
            raise ScreenObservationError("screen_capture_empty", "截图全透明，不能据此判断窗口状态；请核对屏幕录制权限或换用目标窗口截图。")
        sample = rgba.convert("RGB").resize((160, 100))
        if max(high for _, high in sample.getextrema()) <= 3:
            raise ScreenObservationError("screen_capture_empty", "截图全黑，不能当成窗口不存在；请核对屏幕录制权限或换用目标窗口截图，不要重复识别黑图。")
        return sample.tobytes()


class ScreenObservationGuard:
    """One foreground request, independent of successful shell/catalog probes."""
    def __init__(self):
        self.samples: dict[str, tuple[bytes, int]] = {}
        self.empty_count = 0

    def invalid(self) -> None:
        self.empty_count += 1
        if self.empty_count >= 3:
            raise ScreenObservationError("screen_no_progress", "连续三次得到无效截图，已停止重复识屏；请检查截图权限/目标窗口，不能把黑图当作窗口不存在。")

    def observe(self, target: str, sample: bytes) -> int:
        self.empty_count = 0
        previous, count = self.samples.get(target, (b"", 0))
        # Ignore tiny rendering/clock noise, but compare against the original
        # anchor so gradual changes do not disappear through adjacent diffs.
        changed = sum(max(abs(a - b) for a, b in zip(sample[i:i + 3], previous[i:i + 3])) > 12
                      for i in range(0, len(sample), 3)) if previous else len(sample) // 3
        same = bool(previous) and changed <= 16  # at most 0.1% of sampled pixels
        count = count + 1 if same else 1
        self.samples[target] = (previous if same else sample, count)
        if count >= 3:
            raise ScreenObservationError("screen_no_progress", "连续三次观察画面没有实质变化，已停止重复识屏；请依据已有回执检查目标应用/焦点，换操作路径或说明阻塞原因。")
        return count


async def _do_screen_capture(target: str = "desktop") -> Path:
    is_desktop = target.lower().strip() != "app"
    capture_dir = _get_capture_dir()
    filename = f"screen_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:19]}.png"
    output_path = capture_dir / filename

    if is_desktop:
        # 避让逻辑：短暂隐藏智能体窗口
        hidden = await set_window_visibility(False)
        if not hidden:
            raise RuntimeError("窗口避让不可用，无法保证 desktop 截图隐藏自身；可明确使用 target='app' 截取包含自身的画面。")
        try:
            # Cancellation during the compositor delay must restore the window.
            await asyncio.sleep(0.25)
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
    questions: list[dict] | None = None,
    *, observation_guard: ScreenObservationGuard | None = None,
) -> str:
    try:
        out_path = await _do_screen_capture(target=target)
    except Exception as e:
        return f"屏幕截图失败: {e}"

    try:
        sample = await asyncio.to_thread(_screen_sample, out_path)
    except ScreenObservationError:
        if observation_guard is not None:
            observation_guard.invalid()
        raise
    count = observation_guard.observe(target, sample) if observation_guard is not None else 1

    if questions:
        result = await judge_image_file(str(out_path), questions)
    else:
        clean_prompt = prompt.strip() if prompt and prompt.strip() else "请详细分析当前屏幕上的活动窗口、文字、代码或报错信息。"
        result = await read_image.ainvoke({"path": str(out_path), "prompt": clean_prompt})

    if count == 2:
        result += "\n[运行时观察] 本次与上次画面没有实质变化。不要再次识屏确认同一状态；按已有回执核对应用身份、焦点或选择另一条操作路径。"
    return result


def _sync_inspect_screen(
    prompt: str = "请详细分析当前屏幕上的活动窗口、文字、代码或报错信息。",
    target: str = "desktop",
    questions: list[dict] | None = None,
) -> str:
    return _run_coroutine_sync(
        _async_inspect_screen(prompt=prompt, target=target, questions=questions)
    )


inspect_screen = StructuredTool.from_function(
    func=_sync_inspect_screen,
    coroutine=_async_inspect_screen,
    name="inspect_screen",
    description="截取设备屏幕画面并判定内容。\n\nquestions（判断类问题优先）：是/否、选一个、打分、找位置都传这个，直接走判断模型（Jev），不调用 Vision，快且便宜：每项形如 {\"key\": \"has_error\", \"type\": \"noul|choice|score|box\", \"question\": \"屏幕里是否有红色报错？\"}（choice 带 options，score 带 criteria）。传了 questions 就忽略 prompt。\nprompt：只有需要自由描述细节（代码内容、报错全文、页面布局）时才用，走 Vision 视觉模型，慢也贵。判断类问题不要先用 prompt 跑一遍再调 judge_image，同一张图只跑一次。\ntarget:\n  - \"desktop\": （默认）用于查看外部桌面、IDE、终端、浏览器或其他应用。自动将智能体窗口短暂隐藏避让后再截屏。\n  - \"app\"：用于查看智能体自身软件界面，不隐藏当前窗口。",
)


async def _do_camera_capture(device_index: int = 0) -> Path:
    capture_dir = _get_capture_dir()
    filename = f"camera_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:19]}.jpg"
    output_path = capture_dir / filename
    backend = get_camera_backend()
    await backend.capture(output_path, device_index=device_index)
    return output_path


async def _async_capture_camera(device_index: int = 0) -> str:
    try:
        out_path = await _do_camera_capture(device_index=device_index)
        return f"摄像头照片已保存: {out_path.as_posix()}"
    except Exception as e:
        return f"摄像头拍摄失败: {e}"


def _sync_capture_camera(device_index: int = 0) -> str:
    return _run_coroutine_sync(_async_capture_camera(device_index=device_index))


capture_camera = StructuredTool.from_function(
    func=_sync_capture_camera,
    coroutine=_async_capture_camera,
    name="capture_camera",
    description=(
        "调用当前设备的物理摄像头拍摄单张照片并保存为图片文件。\n\n"
        "device_index: 可选。摄像头设备序号，默认 0（前置/主摄）。若有多摄或外接 USB 摄像头可指定 1、2 等。"
    ),
)


async def _async_inspect_camera(
    prompt: str = "请详细描述当前摄像头拍摄到的画面内容，包括人物动作、手持物体、环境与关键细节。",
    device_index: int = 0,
    questions: list[dict] | None = None,
) -> str:
    try:
        out_path = await _do_camera_capture(device_index=device_index)
    except Exception as e:
        return f"摄像头拍摄失败: {e}"

    if questions:
        return await judge_image_file(str(out_path), questions)

    clean_prompt = (
        prompt.strip()
        if prompt and prompt.strip()
        else "请详细描述当前摄像头拍摄到的画面内容，包括人物动作、手持物体、环境与关键细节。"
    )
    return await read_image.ainvoke({
        "path": str(out_path),
        "prompt": clean_prompt,
    })


def _sync_inspect_camera(
    prompt: str = "请详细描述当前摄像头拍摄到的画面内容，包括人物动作、手持物体、环境与关键细节。",
    device_index: int = 0,
    questions: list[dict] | None = None,
) -> str:
    return _run_coroutine_sync(
        _async_inspect_camera(prompt=prompt, device_index=device_index, questions=questions)
    )


inspect_camera = StructuredTool.from_function(
    func=_sync_inspect_camera,
    coroutine=_async_inspect_camera,
    name="inspect_camera",
    description=(
        "调用当前设备的物理摄像头拍摄画面并判定内容。\n\n"
        "questions（判断类问题优先）：是/否、选一个、打分、找位置都传这个，直接走判断模型（Jev），不调用 Vision，快且便宜："
        "每项形如 {\"key\": \"person_crying\", \"type\": \"noul|choice|score|box\", \"question\": \"画面里的人是否在哭？\"}。传了 questions 就忽略 prompt。\n"
        "prompt：只有需要自由描述细节（画面里有什么、白板上写了什么）时才用，走 Vision 视觉模型，慢也贵。"
        "判断类问题不要先用 prompt 跑一遍再调 judge_image，同一张图只跑一次。\n"
        "device_index: 可选。摄像头设备序号，默认 0（主摄）。"
    ),
)
