"""项目作用域判定的唯一口径（A 派发 / 语音委托 / B 未绑定门控共用）。

只看任务事实：目标文本里是否出现「项目类目标」（仓库、源码、当前实现……），或
项目内的相对代码文件被拿去做读取/修改。不扫「文件」「可读」这类泛词汇——它们会把
「新建一个绝对路径的单文件产物」误判成要读既有项目内容，从而逼用户在 UI 手动绑定
项目；绝对路径产物本身不依赖项目作用域。
"""

from __future__ import annotations

import re

PROJECT_FILE_REFERENCE_RE = re.compile(
    r"(?<![\w.-])[\w][\w ._-]{0,120}\."
    r"(?:md|mdx|txt|rst|pdf|docx|xlsx|csv|ts|tsx|js|jsx|py|rs|go|java|json|ya?ml)"
    r"(?![\w.-])",
    re.IGNORECASE,
)
PROJECT_ACCESS_VERBS = (
    "读取", "读", "查看", "看", "分析", "打开", "查找", "搜索", "修改", "开发", "实现", "修复",
)

# 任务正文是任务描述而非用户的项目操作请求：正文里出现「二手解读」「未查清」
# 这类词并不代表要读工作区。只认任务事实——目标没有固定项目作用域，且目标/
# 完成信号明确要求读写项目文件或仓库代码。
TASK_PROJECT_TARGETS = (
    "项目文件", "项目源码", "项目代码", "项目内", "仓库", "源码", "代码库", "代码",
    "实现情况", "当前实现", "现在的实现", "现有实现", "目前实现", "工作区", "文件内容",
)
TASK_PROJECT_ACTIONS = (
    "读取", "查看", "看下", "检查", "审阅", "修改", "修复", "重构", "删除", "移除",
    "拆除", "调试", "运行测试", "写入", "编辑", "替换", "提交代码", "实现",
)

# 绝对路径自带的文件名不是「项目内文件引用」：/Users/x/whack-a-mole.html 之于项目
# 没有任何意义，先剥掉再判断，才不会把「在某个绝对路径下新建文件」当成仓库工作。
_ABSOLUTE_PATH_RE = re.compile(r"(?:~|(?<![\w.~])/)[\w./\-]*")


def _without_absolute_paths(text: str) -> str:
    return _ABSOLUTE_PATH_RE.sub(" ", text or "")


def has_project_file_reference(text: str) -> bool:
    """文本是否引用了项目内相对路径的代码/文档文件（绝对路径不算）。"""
    return bool(PROJECT_FILE_REFERENCE_RE.search(_without_absolute_paths(text)))


def task_requires_project(objective: str, success_signal: str = "") -> bool:
    """任务是否真的需要项目作用域（只看任务事实，不看委托措辞）。"""
    text = f"{objective or ''}\n{success_signal or ''}"
    file_reference = has_project_file_reference(text)
    if any(target in text for target in TASK_PROJECT_TARGETS):
        return file_reference or any(action in text for action in TASK_PROJECT_ACTIONS)
    # 没有项目类目标词时只认一种强信号：项目内相对文件 + 访问/修改动作。
    return file_reference and any(verb in text for verb in PROJECT_ACCESS_VERBS)
