"""模型主动请求人确认的入口。

它和「工具授权」是两件事：

- 授权（``core/approval_rules`` + ``AUTH_REQUIRED_TOOLS``）问的是「这个工具、这组
  参数能不能执行」，按预先写好的规则判定，覆盖的是代码作者预见得到的写法；
- 确认问的是「这件事该不该先问人」，只有理解任务的人能判断——提交订单、付款、
  删除数据、改系统设置、对外发送，这些动作的工具名和参数都看不出危险。

所以本工具不执行任何操作，只负责把「我打算做什么、为什么需要确认」交出去：

- 无人值守运行（日程、B 自主循环）里调用它，当前运行立即转成 blocked 并登记一条
  待办，等用户在场时处理；
- 前台对话里调用它，只返回一句提示，由模型直接向用户说明并停下。

它不替代授权：模型漏判时，授权层仍然按参数拦真正的危险写法。
"""

from __future__ import annotations

from langchain_core.tools import tool

_RISK_LABELS = {
    "order": "提交订单或采购",
    "payment": "资金操作",
    "delete": "删除或覆盖数据",
    "settings": "修改设置",
    "send": "对外发送",
    "write_outside": "写入工作区之外的路径",
    "other": "需要确认的操作",
}


@tool
def request_confirmation(
    reason: str,
    planned_action: str,
    risk: str = "other",
) -> str:
    """在动手做「影响大、不好撤销」的事之前，先把打算做的事交给人确认。

    准备做下列动作时，必须先调用本工具，再决定要不要继续：

    - order：提交订单、下单、采购、确认报价
    - payment：付款、转账、退款、改价
    - delete：删除文件或数据、覆盖用户已有内容、清空目录
    - settings：修改应用设置、系统偏好、账号或权限配置
    - send：发邮件、发消息、公开发布内容、对外提交表单
    - write_outside：往工作区之外的路径写入（用户目录、下载目录、公司资料等）
    - other：其他难以撤销、影响用户资产或声誉的操作

    不需要调用：只读查询、分析、在临时目录或工作区内写草稿。

    调用后不要继续执行该动作，等用户回复。无人值守运行时它会直接把这次运行
    停下并登记待办——不要改用文字说「我在这里等你确认」，那不会通知到用户。

    Args:
        reason: 为什么停在这里。要写成不了解上下文的人也能看懂的一段话：这个任务
            原本要做什么、你已经做到哪一步、为什么必须问。不要只写「需要确认」
            「需要授权」「需要先确定项目」这类短语——用户看到的就是这句话，看不出
            前因后果就没法判断该不该放行。
        planned_action: 接下来打算做什么，具体到对象和范围（改哪个文件、往哪写、
            下哪笔单），让用户能判断这一步会不会出问题。
        risk: 风险类别，取 order/payment/delete/settings/send/write_outside/other。
    """
    label = _RISK_LABELS.get(str(risk or "").strip().lower(), _RISK_LABELS["other"])
    action = " ".join(str(planned_action or "").split())[:500]
    why = " ".join(str(reason or "").split())[:500]
    return (
        f"已登记待确认事项（{label}）：{action or '未说明具体动作'}\n"
        f"原因：{why or '未说明'}\n"
        "请直接向用户说明这件事并停下，等用户确认后再执行；不要自行继续。"
    )
