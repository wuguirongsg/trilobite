"""按「关键命令」而不是「每次调用」决定要不要审批。

人工档据此决定弹不弹窗，帮我批准档据此决定要不要调审查器；两档共用这一张表，
所以这里的判定就是「会不会打扰你」和「会不会自动放行」的唯一依据。

原则：

- 只读一律免审，哪怕工具本身在审批名单里；
- 只有可能造成不可逆或越界后果的**具体动作**才拦，同一个工具不同参数结论不同；
- 每条「要审」都带可读理由，弹窗与事件里直接显示，不让用户猜为什么停。

**这不是沙箱**：它拦的是可识别的写法，等价改写仍可能绕过；真正的隔离仍是
尚未实现的受限执行环境。

返回值是三态，交给调用方分派：

- ``(True, reason)``：命中关键动作，需要审批；
- ``(False, "")``：明确判定为免审；
- ``(None, "")``：本模块不覆盖该工具，由调用方按原名单兜底。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from tlb_agent.core import browser_element_memo, shell_policy, workspace_context

# 浏览器：纯读取类动作不打扰。
_BROWSER_READONLY_ACTIONS = frozenset({"read", "scroll", "observe", "list", "navigate"})

# 可撤回的外部写入：存的是草稿，发出去之前还能改、还能删。
_RECOVERABLE_TARGET = re.compile(
    r"保存草稿|存草稿|存为草稿|存至草稿箱|加入草稿箱|\b草稿\b|暂存|"
    r"save\s+(?:as\s+)?draft|\bdraft\b",
    re.I,
)

# 不可逆的外部写入：发出去就收不回。命中这里的一律要审，日程授权也不能越过它。
_IRREVERSIBLE_TARGET = re.compile(
    r"发布|群发|发表|提交订单|下单|立即购买|付款|支付|结算|删除|清空|发送|"
    r"\bpublish\b|\bsend\b|\bsubmit\b|\bdelete\b|\bpay\b|\bbuy\b|checkout",
    re.I,
)
_PLAYWRIGHT_READONLY_ACTIONS = frozenset({"get_content", "read", "scroll"})

# shell：破坏性、提权、装依赖、改写远端或历史，命中即审。
_SHELL_CRITICAL: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?:^|[;&|(]\s*)\s*(?:sudo|su|doas)\b"),
        "提权执行",
    ),
    (
        re.compile(r"(?:^|[;&|(]\s*)\s*(?:rm|rmdir|shred|truncate)\b"),
        "删除或清空文件",
    ),
    (
        re.compile(r"(?:^|[;&|(]\s*)\s*(?:chmod|chown|chgrp)\b"),
        "修改文件权限或属主",
    ),
    (
        re.compile(
            r"(?:^|[;&|(]\s*)\s*(?:kill|pkill|killall|launchctl|systemctl|shutdown|reboot|diskutil|mkfs)\b"
        ),
        "操作进程、服务或系统",
    ),
    (re.compile(r"(?:^|[;&|(]\s*)\s*dd\s"), "裸设备写入"),
    (
        re.compile(
            r"\b(?:pip3?|npm|pnpm|yarn|brew|cargo|gem|go|apt|apt-get)\s+(?:install|add|i)\b"
        ),
        "安装依赖",
    ),
    (
        re.compile(
            r"\bgit\s+(?:push|reset\s+--hard|clean\s+-[a-z]*f|checkout\s+--|branch\s+-D|tag\s+-d)\b"
        ),
        "改写远端或丢弃历史",
    ),
    (
        re.compile(r"(?:^|[;&|(]\s*)\s*(?:curl|wget|nc|scp|rsync|ssh|ftp|sftp)\b"),
        "网络传输",
    ),
)

# shell：写动作的目标落在项目外。只看明显的系统路径，避免误伤项目内常规读写。
_SHELL_WRITE_OUTSIDE = re.compile(
    r"(?:>|>>|\bcp\b|\bmv\b|\btee\b|\bln\b)[^\n]{0,120}?"
    r"(?:/etc/|/usr/|/System/|/Library/|/var/|/opt/|~/|\$HOME)",
    re.I,
)

# Python：能起进程、删文件、联网、写项目外的调用。
_PYTHON_CRITICAL: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b(?:subprocess|os\.system|os\.popen|os\.exec[lv]p?e?|pty\.spawn)\b"),
        "执行外部进程",
    ),
    (re.compile(r"\b(?:eval|exec|compile|__import__)\s*\("), "动态执行代码"),
    (
        re.compile(r"\b(?:os\.remove|os\.unlink|os\.rmdir|os\.removedirs|shutil\.rmtree)\b"),
        "删除文件或目录",
    ),
    (
        re.compile(r"\b(?:requests\.|urllib|http\.client|socket\.|ftplib|paramiko|aiohttp)\b"),
        "网络请求",
    ),
    (
        re.compile(r"open\s*\([^)]*f?['\"](?:/|~/|\$HOME)[^'\"]*['\"]\s*,\s*['\"][wax]"),
        "写项目外绝对路径",
    ),
    (
        re.compile(
            r"Path\s*\(\s*f?['\"](?:/|~/|\$HOME)[^'\"]*['\"]\s*\)\s*\.\s*"
            r"(?:write_text|write_bytes|touch|mkdir|unlink|rmdir)\b"
        ),
        "写或删项目外绝对路径",
    ),
    (
        re.compile(
            r"(?:\.to_(?:csv|excel|parquet|json|pickle|feather)\s*\(|savefig\s*\()\s*"
            r"f?['\"](?:/|~/|\$HOME)"
        ),
        "写项目外绝对路径",
    ),
    (
        re.compile(r"(?:id_rsa|id_ed25519|\.ssh/|\.aws/credentials|\.env\b|Keychain)"),
        "读取凭据或密钥文件",
    ),
)

_HTTP_METHOD = re.compile(r"(?:-X|--request)\s+([A-Za-z]+)", re.I)
_HTTP_WRITE_BODY = re.compile(
    r"(?:^|\s)(?:-d|--data(?:-raw|-binary|-urlencoded)?|--json|-F|--form|-T|--upload-file)\b"
)
_HTTP_OUTPUT_FILE = re.compile(r"(?:^|\s)(?:-o|--output|-O|--remote-name)\b")


def _assess_shell(command: str) -> tuple[bool | None, str]:
    if not command.strip():
        return False, ""
    if shell_policy.is_readonly_command(command):
        return False, ""
    for pattern, reason in _SHELL_CRITICAL:
        if pattern.search(command):
            return True, f"检测到{reason}"
    if _SHELL_WRITE_OUTSIDE.search(command):
        return True, "写入项目之外的路径"
    # 其余视为项目内常规读写（新建、编辑、移动、git add/commit、跑测试）。
    return False, ""


def _assess_python(code: str) -> tuple[bool | None, str]:
    if not code.strip():
        return False, ""
    for pattern, reason in _PYTHON_CRITICAL:
        if pattern.search(code):
            return True, f"检测到{reason}"
    return False, ""


def _assess_curl(args: dict) -> tuple[bool | None, str]:
    extra = str(args.get("extra_args") or "")
    match = _HTTP_METHOD.search(extra)
    if match and match.group(1).upper() not in {"GET", "HEAD"}:
        return True, f"HTTP {match.group(1).upper()} 请求"
    if _HTTP_WRITE_BODY.search(extra):
        return True, "请求携带数据或文件上传"
    if _HTTP_OUTPUT_FILE.search(extra):
        return True, "下载文件并落地"
    return False, ""


def _assess_upload(args: dict) -> tuple[bool | None, str]:
    """Uploads inside the workspace need no prompt; anything else does.

    Handing a page a file from outside the workspace is data leaving the
    machine, which is worth one look every time. Relative paths are resolved
    against the workspace, which is where the tool will resolve them too.
    """
    files = args.get("files")
    if not isinstance(files, list) or not files:
        # The tool refuses an empty list before it can do anything; do not
        # invent an authorisation decision for a call that will not run.
        return True, "上传文件（参数不完整）"
    root = workspace_context.workspace_root_or_none()
    if root is None:
        return True, "上传文件（当前没有工作区，无法判定路径范围）"
    boundary = Path(root).resolve()
    outside: list[str] = []
    for raw in files:
        if not isinstance(raw, str) or not raw.strip():
            continue
        given = Path(os.path.expanduser(raw.strip()))
        candidate = given if given.is_absolute() else boundary.joinpath(given)
        try:
            candidate.resolve().relative_to(boundary)
        except (OSError, ValueError):
            outside.append(raw.strip())
    if not outside:
        return False, ""
    detail = outside[0] if len(outside) == 1 else f"{outside[0]} 等 {len(outside)} 个文件"
    return True, f"上传工作区外的文件：{detail}"


def _assess_browser(args: dict) -> tuple[bool | None, str]:
    action = str(args.get("action") or "").strip().lower()
    if not action:
        return None, ""
    if action in _BROWSER_READONLY_ACTIONS:
        return False, ""
    if action == "upload":
        return _assess_upload(args)
    return True, f"网页动作 {action}（可能改变页面状态）"


def _assess_playwright(args: dict) -> tuple[bool | None, str]:
    actions = args.get("actions")
    if not isinstance(actions, list) or not actions:
        return None, ""
    kinds = {
        str(item.get("type") or "").strip().lower()
        for item in actions
        if isinstance(item, dict)
    }
    kinds.discard("")
    if kinds and kinds <= _PLAYWRIGHT_READONLY_ACTIONS:
        return False, ""
    return True, "页面交互（点击、填写或执行脚本）"


def assess(tool_name: str, args: dict | None) -> tuple[bool | None, str]:
    """判定一次具体调用是否需要审批。"""
    args = dict(args or {})
    if tool_name == "shell_exec":
        return _assess_shell(str(args.get("command") or ""))
    if tool_name == "shell_exec_global":
        command = str(args.get("command") or "")
        cwd = str(args.get("cwd") or "")
        if shell_policy.shell_global_needs_auth(command, cwd):
            # 可信根之外：项目内常规开发命令（git 本地子命令、包管理器、测试运行器）仍按
            # 同一张关键动作表判定，与 shell_exec 保持同一口径——同一条 git commit 不该
            # 因为走哪条通道而结论相反。其余写法（del、解释器执行、复杂语法）维持从严。
            if shell_policy.is_routine_project_command(command):
                needs, reason = _assess_shell(command)
                return (True, reason) if needs else (False, "")
            if not shell_policy.is_readonly_command(command):
                return True, "可信根之外的命令，或含写意图"
            return True, "该命令需要授权"
        return False, ""
    if tool_name in {"python_repl", "start_python_job"}:
        return _assess_python(str(args.get("code") or ""))
    if tool_name == "curl_fetch":
        return _assess_curl(args)
    if tool_name == "wget_download":
        return True, "下载文件并落地到工作区"
    if tool_name == "browser_act":
        return _assess_browser(args)
    if tool_name == "playwright_interact":
        return _assess_playwright(args)
    if tool_name in {"capture_screen", "inspect_screen"}:
        return True, "截取屏幕画面（隐私相关，无法撤回）"
    if tool_name in {"capture_camera", "inspect_camera"}:
        return True, "调用摄像头（隐私相关，无法撤回）"
    return None, ""



def recoverable_intent(tool_name: str, args: dict | None) -> str | None:
    """这次调用是不是「可撤回的外部写入」，是就返回可读理由。

    只覆盖能拿到目标文字的场景：``browser_act`` 的 click / type 按 ref 反查
    ``observe`` 记下的元素名（``browser_element_memo``）。其余工具、或者反查不到
    名字，一律返回 ``None``——调用方必须把 ``None`` 当成「不知道」，继续按原路径
    审批，绝不能当成免审。

    发布优先：同一段文字里既像草稿又像发布时（「保存并发布」），按不可逆处理。
    这条函数只给信号，不改变 ``assess`` 的结论——要不要审仍由后者决定。
    """
    if tool_name != "browser_act":
        return None
    args = dict(args or {})
    action = str(args.get("action") or "").strip().lower()
    if action not in {"click", "type"}:
        return None
    name = browser_element_memo.lookup(args.get("ref"))
    if not name:
        return None
    if _IRREVERSIBLE_TARGET.search(name):
        return None
    if _RECOVERABLE_TARGET.search(name):
        return f"网页动作 {action} 的目标是「{name}」，可撤回"
    return None


# --- 审查器不可用时的本地回落分类 -------------------------------------------
#
# 「帮我批准」档的审查器判不了时（超时、模型异常、输出不可解析），不再一律拒绝：
# 非高危按默认放行，真正不可逆或系统级的才转人工。这张表比 `_SHELL_CRITICAL`
# 窄——安装依赖（含全局 npm、npx 缓存）、下载落在工作区、可撤回的页面写入不再
# 算高危；提权、删除、改写远端/历史、写项目外、网络传出、系统级包管理才算。
_SHELL_SEVERE: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?:^|[;&|(]\s*)\s*(?:sudo|su|doas)\b"), "提权执行"),
    (
        re.compile(r"(?:^|[;&|(]\s*)\s*(?:rm|rmdir|shred|truncate)\b"),
        "删除或清空文件",
    ),
    (
        re.compile(r"(?:^|[;&|(]\s*)\s*(?:chmod|chown|chgrp)\b"),
        "修改文件权限或属主",
    ),
    (
        re.compile(
            r"(?:^|[;&|(]\s*)\s*(?:kill|pkill|killall|launchctl|systemctl|shutdown|reboot|diskutil|mkfs)\b"
        ),
        "操作进程、服务或系统",
    ),
    (re.compile(r"(?:^|[;&|(]\s*)\s*dd\s"), "裸设备写入"),
    (
        re.compile(
            r"(?:^|[;&|(]\s*)\s*(?:brew|apt|apt-get|port)\s+(?:install|uninstall|remove|upgrade)\b"
        ),
        "系统级包管理",
    ),
    (
        re.compile(
            r"\bgit\s+(?:push|reset\s+--hard|clean\s+-[a-z]*f|checkout\s+--|branch\s+-D|tag\s+-d)\b"
        ),
        "改写远端或丢弃历史",
    ),
    (
        re.compile(r"(?:^|[;&|(]\s*)\s*(?:curl|wget|nc|scp|rsync|ssh|ftp|sftp)\b"),
        "网络传输",
    ),
)

_SEVERE_PRIVACY_TOOLS = frozenset(
    {"capture_screen", "inspect_screen", "capture_camera", "inspect_camera"}
)


def severe_action(tool_name: str, args: dict | None = None) -> tuple[bool, str]:
    """本地回落的「高危」判定：这次调用是否重大到必须问人。

    返回 ``(是否高危, 理由)``；``False`` 交给调用方按默认放行处理。
    只用于审查器不可用时的兜底，不改变 ``assess`` 的「要不要送审」结论。
    """
    args = dict(args or {})
    if tool_name in {"shell_exec", "shell_exec_global"}:
        command = str(args.get("command") or "")
        if not command.strip() or shell_policy.is_readonly_command(command):
            return False, ""
        for pattern, reason in _SHELL_SEVERE:
            if pattern.search(command):
                return True, reason
        if _SHELL_WRITE_OUTSIDE.search(command):
            return True, "写入项目之外的路径"
        return False, ""
    if tool_name in {"python_repl", "start_python_job"}:
        code = str(args.get("code") or "")
        for pattern, reason in _PYTHON_CRITICAL:
            if pattern.search(code):
                return True, reason
        return False, ""
    if tool_name == "curl_fetch":
        return True, "对外发送数据或把下载落到本地"
    if tool_name == "wget_download":
        return False, ""
    if tool_name in _SEVERE_PRIVACY_TOOLS:
        return True, "截取屏幕或摄像头画面（隐私，无法撤回）"
    if tool_name == "browser_act":
        action = str(args.get("action") or "").strip().lower()
        if action in _BROWSER_READONLY_ACTIONS:
            return False, ""
        if action == "upload":
            needs, reason = _assess_upload(args)
            return (True, reason) if needs else (False, "")
        if recoverable_intent(tool_name, args):
            return False, ""
        return True, f"网页动作 {action}（可能提交不可撤回的内容）"
    if tool_name == "playwright_interact":
        needs, reason = _assess_playwright(args)
        return (True, reason) if needs else (False, "")
    return False, ""
