"""Shared domain operations; model callers never receive a resource lease."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field

from .schema import Draft, StrictModel
from .service import get_presentations


class PresentationRequest(StrictModel):
    action: Literal["describe", "draft", "prepare", "status", "cancel", "validate", "commit", "show", "inspect", "act", "link", "open_link"]
    args: dict = Field(default_factory=dict)


GUIDANCE = """交互结果流程：draft → prepare → status(等待终态prepared) → validate → status(终态validated) → commit → show。
依赖使用精确npm版本；不修改产品/用户项目依赖，不安装插件。static-assets用deps/<package>/<asset>相对路径；browser-bundle支持npm import，由受管esbuild构建。
默认生成标准HTML/JS，使用产品模板样式presentation-document/explain/explore、presentation-stage/controls。SDK与CSS会自动注入。
页面：const api=await Presentation.connect(); let state={...api.initialState}; 创建实际图形；api.register({serialize:()=>state,restore:async value=>{state=value;实际更新图形},actions:{操作名:{inputSchema:有界JSONschema,run:async args=>{修改state和画面}}},suspend:()=>停止动画,dispose:()=>释放资源}); api.ready({summary:'如何交互'}); 用户完成拖动后api.changed()。
操作名只接受小写字母数字下划线；state/actions用object/properties/required/additionalProperties及number/string/array等schema，无$ref。动作必须更新实际画面，不接受JS字符串。
checks可指定{selector,fill/click/text/svg_path:true}或{action,args,state:{预期字段值}}；svg_path选择实际曲线路径，不能只验证坐标轴。至少验证一次交互，图形需有标签/单位、重置和说明。
准备与验证异步，返回的job/draft状态不等于成功。验证失败查原因后修正为新草稿。commit只保存已验证内容；show确认回执后才说已展示。语音保持简短。
需要WebAssembly时manifest.wasm=true并声明全部本地wasm/loader资源，不能开启JS eval；SharedArrayBuffer/跨源隔离或在线服务不在v1支持范围，须如实说明。外部页面用link保存，再show；用户要求打开原网页时open_link，只按Host回执判断。
inspect取得state_seq和actions后act，携带expected_state_seq与稳定request_id。未知回执不重发；用户交互优先。历史只查看，不恢复任务/语音。新库查官方文档，不假设所有npm包浏览器兼容；不临时使用远程CDN或unsafe-eval。
模板布局：document为阅读正文；explain为图形主区+参数/说明；explore为场景+精简操作。沿用主题，不引入任意UI系统。
"""


async def operate(action: str, args: dict, *, owner: str, thread_id: str, turn_id: str):
    from tlb_agent.voice.results import PresentMarkdown, ResultStore
    service = get_presentations()
    results = ResultStore(service.data_root)
    if action == "describe":
        return {"ok": True, "guidance": GUIDANCE, "draft_schema": Draft.model_json_schema(),
                "templates": json.loads((Path(__file__).parent / "assets/templates.json").read_text(encoding="utf-8")),
                "operations": {"draft": "Draft object", "prepare/status/cancel/validate/commit": "{draft_id}",
                               "show/inspect": "{result_id,revision}",
                               "act": "{result_id,revision,operation,args,expected_state_seq,request_id}",
                               "link": "{title,url}"}}
    if action == "draft":
        return {"ok": True, "draft_id": service.store.draft(Draft.model_validate(args), owner)}
    if action in {"prepare", "status", "cancel", "validate", "commit"}:
        if set(args) - {"draft_id", "result_id", "expected_revision"}:
            raise ValueError("unexpected draft arguments")
        identifier = args["draft_id"]
        source = service.store.source(identifier, owner)
        if action in {"prepare", "validate"}:
            return {"ok": True, **service.start(identifier, owner, validate=action == "validate")}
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
                await asyncio.wait({task}, timeout=2)
                job = service.job(identifier)
            return {"ok": True, **job}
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
