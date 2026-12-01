"""应用检查工具：四个应用包共享的只读入口（设计 5.2）。

为什么单独成文件：`app_inspect` 必须是被四个包共同引用的**同一个工具实例**。
`tools_for_packs` 目前按工具名去重、取首个命中的实例，如果四个包各自构造同名工具，
模型看到的说明与参数会随加载顺序变化，等于把差异藏在了装配顺序里。
"""

from __future__ import annotations

import json

from langchain_core.tools import tool

from tlb_agent.core import host_client

APP_INSPECT_DOMAINS = ("state", "config")


@tool
def app_inspect(domain: str = "state", query: str = "") -> str:
    """读取当前应用状态或配置（已脱敏，不含密钥）。

    domain=state：所在页面、打开的文件、设置栏目与可用动作。
        ui.activeProjectId / ui.activeProjectTab / ui.gallerySection 是当前停留位置
        （项目页在看哪个项目、项目页标签、Gallery 分区）；导航前后都读它核对，
        不要凭记忆假设自己停在哪一页。
    domain=config：大模型、Git、搜索引擎、工作区环境与扩展开关。
    """
    if domain not in APP_INSPECT_DOMAINS:
        return json.dumps(
            {
                "ok": False,
                "code": "invalid_args",
                "summary": f"未知 domain：{domain}；可用 state / config",
            },
            ensure_ascii=False,
        )
    reader = host_client.get_app_state if domain == "state" else host_client.get_app_config
    payload = reader()
    return json.dumps({"ok": True, "domain": domain, "data": payload}, ensure_ascii=False)


def background_app_read_tools():
    """后台 B 轮次可用的只读感知工具。

    应用控制已从常驻集合迁出，但 B 在自主循环里仍需要知道用户当前在哪、配置是否就绪。
    这里只放行**只读感知**，不放行任何导航、文件打开或设置切换。
    """
    from tlb_agent.tools.app_control import get_app_config, get_app_state

    return (get_app_state, get_app_config)
