"""TUI 命令清单：命令名的**唯一定义处**。

历史问题：命令名同时硬编码在 ``app._run_command`` 的分派字典与 ``app._print_help``
的帮助文本里——加一个命令要改两处，忘一处就出现「能执行但 /help 里没有」。
现在分派与帮助、以及输入 ``/`` 时的候选菜单，全部从 :data:`COMMANDS` 生成。

``handler`` 存**方法名**而不是函数对象：本模块不 import ``app``（避免循环依赖），
App 侧用 ``getattr(self, handler)(argument)`` 分派；所有 handler 签名统一为
``(argument: str) -> None``，可以是普通方法也可以是 ``async def``（分派侧会 await）。
"""

from __future__ import annotations

from dataclasses import dataclass

# 帮助正文里 label 列的宽度。命令 label 一律用 ASCII（``<id>`` 而不是 ``<编号>``），
# 所以按字符数补空格就是按列对齐——CJK 只出现在描述一侧。
LABEL_WIDTH = 18


@dataclass(frozen=True)
class Command:
    """一条斜杠命令。"""

    name: str
    description: str
    handler: str
    usage: str = ""
    aliases: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        """补全菜单与帮助里显示的调用形式，如 ``/resume <id>``。"""
        return f"/{self.name} {self.usage}".strip()

    @property
    def help_line(self) -> str:
        return f"{self.label:<{LABEL_WIDTH}}{self.description}"

    @property
    def requires_argument(self) -> bool:
        """必须带参数（``<id>`` 这种）：补全菜单里 Enter 只补全、不直接执行。

        ``/resume`` 空参数会载入最近一个会话——在菜单里回车就悄悄换掉当前会话
        太容易误触，所以这类命令只把 ``/resume `` 填进输入行，让用户自己写 id。
        """
        return self.usage.startswith("<")


COMMANDS: tuple[Command, ...] = (
    Command("help", "显示本帮助", "_cmd_help", aliases=("h",)),
    Command("new", "新建会话", "_cmd_new"),
    Command("sessions", "列出本机 TUI 会话", "_cmd_sessions"),
    Command("resume", "载入会话（省略 id 取最近一个）", "_cmd_resume", usage="<id>"),
    Command("status", "当前实例 / 会话 / run / 模型", "_cmd_status"),
    Command("model", "查看或切换本会话模型", "_cmd_model", usage="[n|name]"),
    Command("setting", "设置：model / theme / thoughts", "_cmd_setting", usage="[item]"),
    Command("cancel", "取消进行中的回合（等同 Ctrl-C）", "_cmd_cancel"),
    Command("skills", "列出可用技能", "_cmd_skills"),
    Command("plans", "列出计划", "_cmd_plans"),
    Command("quit", "退出（Ctrl-D 同）", "_cmd_quit", aliases=("exit", "q")),
)

HELP_FOOTER = (
    "其余输入直接发给主智能体；页面里的提交型界面请用文字答复。\n"
    "运行中不接受新提交：先 Ctrl-C 取消这一轮；输入框里的字不会被清掉。\n"
    "输入 / 弹出候选：↑↓ 选择 · Enter 执行（要参数的命令只补全）· Esc 关闭。"
)


def lookup(token: str) -> Command | None:
    """按名字或别名找命令；``token`` 可带或不带前导 ``/``。"""
    key = (token or "").strip().lstrip("/").lower()
    if not key:
        return None
    for command in COMMANDS:
        if key == command.name or key in command.aliases:
            return command
    return None


def candidates(value: str) -> list[Command]:
    """输入行内容 → 候选命令；返回空列表表示「候选菜单该关」。

    这就是补全的触发语义，只有一条规则：**以 ``/`` 开头、且还没打空格**才算在敲命令。
    因此删掉斜杠（``""``）或输入里出现空格（开始写参数）时，候选立即关闭。
    """
    text = value or ""
    if not text.startswith("/"):
        return []
    if any(char.isspace() for char in text):
        return []
    prefix = text[1:].lower()
    if not prefix:
        return list(COMMANDS)
    matched = [
        command
        for command in COMMANDS
        if command.name.startswith(prefix) or any(alias.startswith(prefix) for alias in command.aliases)
    ]
    return matched


def help_text() -> str:
    """``/help`` 正文：从 :data:`COMMANDS` 生成，不另存一份清单。"""
    return "\n".join([command.help_line for command in COMMANDS] + [HELP_FOOTER])
