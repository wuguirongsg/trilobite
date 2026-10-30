"""项目作用域判定：绝对路径产物不该被当成「要读既有项目内容」。

覆盖 REQ-162：语音委托「在某个绝对路径下新建单文件」曾被关键词门控拦下，
用户被迫回界面手动绑定项目。
"""

from __future__ import annotations

from tlb_agent.core.project_intent import (
    has_project_file_reference,
    task_requires_project,
)

# 用户真实触发的语音委托（验收标准里含「确认文件确实存在并可读」）。
_VOICE_DELEGATION = (
    "在 /Users/wuguirong/whack-a-mole.html 创建一个单文件 HTML 打地鼠小游戏"
    "（不依赖外部资源，可直接双击在浏览器打开）。\n"
    "验收标准：1. 单文件，内联 CSS 和 JS，无外部 CDN/图片依赖。"
    "6. 写完后确认文件确实存在并可读，回报文件绝对路径和已完成的功能要点；"
    "若写入失败或目录无权限，如实回报错误，不要谎称完成。"
)


def test_new_absolute_path_artifact_does_not_need_project():
    assert not task_requires_project(_VOICE_DELEGATION)


def test_absolute_path_code_file_is_not_a_project_reference():
    assert not has_project_file_reference("/Users/wuguirong/game.py 里的计分")
    assert not task_requires_project("在 /Users/wuguirong/game.py 创建一个 pygame 小游戏")
    assert not task_requires_project("修复 /Users/wuguirong/game.py 里的计分 bug")


def test_repository_work_still_requires_project():
    assert task_requires_project("看下 SNN 的现在的实现情况")
    assert task_requires_project("读取仓库源码，定位 snn 自主执行的残留调用点并删除")
    # 项目内相对路径 + 访问动作：即使没有「项目/代码」字样也算仓库工作。
    assert task_requires_project("读取 README.md 并分析")


def test_daily_chat_and_research_do_not_require_project():
    assert not task_requires_project("德生pl330和pl310et有什么区别?")
    assert not task_requires_project("你好，聊聊天吧")
    assert not task_requires_project(
        "产出一份自主智能体市面调查报告，覆盖产品/框架/研究评测/安全治理/真实采用五个维度",
        "每个维度至少 3 条独立来源；明确区分一手来源与二手解读；单列「存疑与未查清」小节",
    )


def test_empty_text_never_requires_project():
    assert not task_requires_project("")
    assert not task_requires_project("", "")
