"""Shared domain operations; model callers never receive a resource lease."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, ValidationError

from .schema import Draft, StrictModel
from .service import get_presentations
from .whiteboard import WHITEBOARD, BoardStep, OpenBoard, scene_seed


class PresentationRequest(StrictModel):
    action: Literal["describe", "draft", "prepare", "status", "cancel", "validate", "commit", "show", "inspect", "act", "link",
                    "open_link", "whiteboard", "whiteboard_step"]
    args: dict = Field(default_factory=dict)


GUIDANCE = """交互结果流程：draft → prepare(等待本步结果) → validate(等待本步结果) → commit → show；仅返回preparing/validating时再status等待，不额外反复轮询已完成的步骤。
依赖使用精确npm版本；不修改产品/用户项目依赖，不安装插件。static-assets用deps/<package>/<asset>相对路径；browser-bundle支持npm import，由受管esbuild构建。
默认生成标准HTML/JS，使用产品模板样式presentation-document/explain/explore、presentation-stage/controls。SDK与CSS会自动注入。
页面：const api=await Presentation.connect(); let state={...api.initialState}; 创建实际图形；api.register({serialize:()=>state,restore:async value=>{state=value;实际更新图形},actions:{操作名:{inputSchema:有界JSONschema,run:async args=>{修改state和画面}}},suspend:()=>停止动画,dispose:()=>释放资源}); api.ready({summary:'如何交互'}); 用户完成拖动后api.changed()。
connect返回Promise，必须await；顶层await只用于type=module脚本，普通script必须用(async()=>{...})()包裹。不能省略connect/register/ready，不能写placeholder代替真实页面；从返回的example_draft生命周期骨架改写。checks在draft里声明，validate只传draft_id，不要把checks放进validate。
操作名只接受小写字母数字下划线；state/actions用object/properties/required/additionalProperties及number/string/array等schema，无$ref。动作必须更新实际画面，不接受JS字符串。
checks可指定{selector,fill/click/text/svg_path:true}或{action,args,state:{预期字段值}}；svg_path选择实际曲线路径，不能只验证坐标轴。至少验证一次交互，图形需有标签/单位、重置和说明。
准备与验证异步，返回的job/draft状态不等于成功。验证失败查原因后修正为新草稿。commit只保存已验证内容；show确认回执后才说已展示。语音保持简短。
需要WebAssembly时manifest.wasm=true并声明全部本地wasm/loader资源，不能开启JS eval；SharedArrayBuffer/跨源隔离或在线服务不在v1支持范围，须如实说明。外部页面用link保存，再show；用户要求打开原网页时open_link，只按Host回执判断。
inspect取得state_seq和actions后act，携带expected_state_seq与稳定request_id。未知回执不重发；用户交互优先。历史只查看，不恢复任务/语音。新库查官方文档，不假设所有npm包浏览器兼容；不临时使用远程CDN或unsafe-eval。
模板布局：document为阅读正文；explain为图形主区+参数/说明；explore为场景+精简操作。沿用主题，不引入任意UI系统。
继续讲解已显示的图时先list_voice_results/read_voice_result确认原结果，再inspect/act或show；不要因为新一轮请求级重载工具就重建整页。只有修改页面内容/修复失败才创建新draft，修正后尽量复用源码，不用python/shell中转占位文件。反复失败应明确说明阻碍，不声称即将完成或继续后台作图。
手绘图、流程和可编辑白板优先whiteboard。传标题和首组图元，模板自动按需准备、保存并展示。之后inspect读取state_seq。语音用whiteboard_step传一组新增图元或要聚焦的ID及一句口播，等待画面保存与播完回执再推进。使用同一展示版本作为实例引用，画面保存后的版本另见result。精确函数曲线和领域交互继续使用通用模板。
"""


def presentation_failure(error):
    """Actionable diagnostics without echoing generated source or user input."""
    if isinstance(error, ValidationError):
        return {"ok": False, "error": "invalid_presentation_arguments", "message": "按describe返回的schema修正字段，不要创建占位草稿。",
                "issues": [{"field": ".".join(str(x)[:80] for x in item["loc"]), "reason": item["type"]}
                           for item in error.errors(include_input=False, include_url=False)[:8]]}
    if isinstance(error, KeyError):
        return {"ok": False, "error": "missing_presentation_argument", "field": str(error.args[0])[:80],
                "message": "缺少操作参数；describe列出了各action的参数形状。"}
    if isinstance(error, ValueError):
        message = str(error)[:600]
        conflict = "state changed" in message
        return {"ok": False, "error": "state_changed" if conflict else "invalid_presentation_operation",
                "message": message, "recovery": "inspect当前状态后再决定，勿盲目重试。" if conflict else "按具体诊断修正，必要时describe核对接口。"}
    return {"ok": False, "error": "presentation_unavailable", "message": "展示资源不可用，请核对已有草稿/结果，勿更换工具绕过。"}


EXAMPLE = {"title": "交互示例", "manifest": {"initial_state": {"value": 1},
    "state_schema": {"type": "object", "properties": {"value": {"type": "number"}}, "required": ["value"]}},
    "files": {"index.html": '''<!doctype html><html><body><h1>交互示例</h1><button id="increment">增加</button><output id="value"></output>
<script type="module">const api=await Presentation.connect();let state={...api.initialState};
function render(){document.querySelector('#value').textContent=String(state.value)}
api.register({serialize:()=>state,restore:async s=>{state={...s};render()},actions:{}});
document.querySelector('#increment').onclick=()=>{state.value++;render();api.changed()};render();await api.ready();</script></body></html>'''},
    "checks": [{"selector": "#increment", "click": True}, {"state": {"value": 2}}]}


async def operate(action: str, args: dict, *, owner: str, thread_id: str, turn_id: str):
    from tlb_agent.voice.results import PresentMarkdown, ResultStore
    service = get_presentations()
    results = ResultStore(service.data_root)
    if action == "describe":
        return {"ok": True, "guidance": GUIDANCE, "draft_schema": Draft.model_json_schema(),
                "templates": json.loads((Path(__file__).parent / "assets/templates.json").read_text(encoding="utf-8")),
                "example_draft": EXAMPLE,
                "whiteboard_schema": OpenBoard.model_json_schema(),
                "whiteboard_step_schema": BoardStep.model_json_schema(),
                "existing_results": results.list(thread_id=thread_id, limit=5),
                "operations": {"draft": "Draft object", "prepare/status/cancel/validate/commit": "{draft_id}",
                               "show/inspect": "{result_id,revision}",
                               "whiteboard": "{title,elements:[{id,type,x,y,width?,height?,text?,points?,start_id?,end_id?,color?}]}",
                               "whiteboard_step": "{result_id,revision,expected_state_seq,step_id,operation,args,text}; operation=apply_scene_patch args={add:[element]} or focus_elements args={ids:[id]}",
                               "act": "{result_id,revision,operation,args,expected_state_seq,request_id}",
                               "link": "{title,url}"}}
    if action == "whiteboard":
        board = OpenBoard.model_validate(args)
        state = scene_seed(board.elements)
        package = await service.whiteboard_package()
        identity = hashlib.sha256(json.dumps(args, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        reference = results.present(PresentMarkdown(title=board.title, markdown="Excalidraw"),
            thread_id=thread_id, turn_id=turn_id, operation=f"whiteboard:create:{turn_id}:{identity}",
            kind="presentation", payload={"package_id": package, "renderer": WHITEBOARD, "scene": state})
        return {"ok": True, "saved": True, "result": reference, "display_requested": False}
    if action == "whiteboard_step":
        raise ValueError("whiteboard_step requires an active voice turn")
    if action == "draft":
        return {"ok": True, "draft_id": service.store.draft(Draft.model_validate(args), owner)}
    if action in {"prepare", "status", "cancel", "validate", "commit"}:
        if set(args) - {"draft_id", "result_id", "expected_revision"}:
            raise ValueError("unexpected draft arguments; checks/files/manifest belong to draft, not prepare/validate/status")
        identifier = args["draft_id"]
        source = service.store.source(identifier, owner)
        if action in {"prepare", "validate"}:
            service.start(identifier, owner, validate=action == "validate")
            task = service.tasks.get(identifier)
            if task:
                await asyncio.wait({task}, timeout=25)
            job = service.job(identifier)
            return {"ok": job["status"] not in {"failed", "cancelled", "interrupted"}, **job}
        if action == "cancel":
            task = service.tasks.get(identifier)
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            return {"ok": True, **service.job(identifier)}
        job = service.job(identifier)
        if action == "status":
            task = service.tasks.get(identifier)
            if task:
                await asyncio.wait({task}, timeout=25)
                job = service.job(identifier)
            return {"ok": job["status"] not in {"failed", "cancelled", "interrupted"}, **job}
        if job["status"] != "validated":
            raise ValueError("package validation required before commit")
        service.store.package(job["package_id"])
        reference = results.present(PresentMarkdown(title=source.title, markdown=source.summary or source.title,
            result_id=args.get("result_id"), expected_revision=args.get("expected_revision")),
            thread_id=thread_id, turn_id=turn_id, operation=f"presentation:{owner}:{turn_id}:{identifier}:{args.get('expected_revision')}",
            kind="presentation", payload={"package_id": job["package_id"]})
        service.set_job(identifier, **{**{k: v for k, v in job.items() if k != "draft_id"}, "result_id": reference["result_id"]})
        return {"ok": True, "saved": True, "result": reference}
    if action == "link":
        if set(args) != {"title", "url"}:
            raise ValueError("link needs title/url")
        url = urlsplit(args["url"])
        if url.scheme not in {"https", "http"} or not url.hostname or url.username or url.password or len(args["url"]) > 4000:
            raise ValueError("invalid external URL")
        fingerprint = hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()
        reference = results.present(PresentMarkdown(title=args["title"], markdown=args["url"]),
            thread_id=thread_id, turn_id=turn_id, operation=f"link:{owner}:{fingerprint}",
            kind="url", payload={"url": args["url"]})
        return {"ok": True, "saved": True, "result": reference}
    result = results.read(args["result_id"], args["revision"])
    if result["status"] != "saved":
        raise ValueError("result deleted")
    if action == "show":
        result.pop("markdown", None)
        result.pop("payload", None)
        return {"ok": True, "result": result, "display_requested": False}
    if action == "open_link":
        from tlb_agent.core import host_client
        if result["kind"] != "url":
            raise ValueError("external URL result required")
        return {"ok": True, **await asyncio.to_thread(host_client._post, "/presentations/open-link",
            {"result_id": args["result_id"], "revision": args["revision"]})}
    if action in {"inspect", "act"}:
        return await service.act(args["result_id"], args["revision"],
            "inspect" if action == "inspect" else args["operation"], args.get("args", {}),
            args.get("expected_state_seq"), args.get("request_id", "inspect"))
    raise ValueError("unknown presentation operation")
