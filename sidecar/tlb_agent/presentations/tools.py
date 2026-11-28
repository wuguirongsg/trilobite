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


PresentationAction = Literal["describe", "draft", "prepare", "status", "cancel", "validate", "commit", "show", "inspect", "act", "link",
                             "open_link", "whiteboard", "whiteboard_step"]
AUTHORING_SKILL = "presentation-authoring"


class PresentationRequest(StrictModel):
    action: PresentationAction = Field(description="选择展示操作；先describe获取共享编写技能和参数schema。")
    args: dict = Field(default_factory=dict, description=(
        "当前action的参数对象。describe用{}或{for_action:操作名}读取该操作的schema。"
        "draft传{title,manifest,files,checks?}；prepare/status/cancel/validate传{draft_id}；"
        "commit传{draft_id,result_id?,expected_revision?}；show/inspect/open_link传{result_id,revision}；"
        "link传{title,url}；whiteboard传{title,elements}。"
        "act必须传{result_id,revision,operation,args,expected_state_seq,request_id}，"
        "内层args是inspect返回的页面动作参数，例如{ids:[元素ID]}。"
        "whiteboard_step仅语音可用，传{result_id,revision,expected_state_seq,step_id,operation,args,text}。"
        "result_id和展示revision取实际回执，expected_state_seq取inspect；保留活动展示revision，保存的新版本另见result。"
    ))


class DescribeArguments(StrictModel):
    for_action: PresentationAction | None = None


class DraftArguments(StrictModel):
    draft_id: str = Field(min_length=1, max_length=128, description="draft实际返回的草稿ID。")
    # Older callers can pass commit metadata to job queries as well.
    result_id: str | None = None
    expected_revision: int | None = Field(default=None, ge=1)


class ResultArguments(StrictModel):
    result_id: str = Field(pattern=r"^[a-f0-9]{32}$", description="实际保存回执中的result_id。")
    revision: int = Field(ge=1, strict=True, description="目标展示的固定修订；活动页面保持show时使用的版本。")


class ActArguments(ResultArguments):
    operation: str = Field(pattern=r"^[a-z][a-z0-9_]{0,59}$", description="inspect返回的actions中的动作名。")
    args: dict = Field(default_factory=dict, description="符合inspect返回的该动作input schema的参数对象。")
    expected_state_seq: int = Field(ge=0, strict=True, description="最近一次inspect或已确认操作回执的state_seq。")
    request_id: str = Field(pattern=r"^[a-zA-Z0-9._:-]{1,120}$", description="稳定操作ID；未知回执先查询，同一操作重试保持ID与内容。")


class LinkArguments(StrictModel):
    title: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=4000)


ACTION_ARGUMENTS = {
    "describe": DescribeArguments, "draft": Draft,
    **dict.fromkeys(("prepare", "status", "cancel", "validate", "commit"), DraftArguments),
    **dict.fromkeys(("show", "inspect", "open_link"), ResultArguments),
    "act": ActArguments, "link": LinkArguments, "whiteboard": OpenBoard, "whiteboard_step": BoardStep,
}


def presentation_failure(error, *, action=None):
    """Actionable diagnostics without echoing generated source or user input."""
    if isinstance(error, ValidationError):
        contract = ACTION_ARGUMENTS.get(action)
        return {"ok": False, "error": "invalid_presentation_arguments", "message": "按当前操作的参数schema修正字段。",
                "issues": [{"field": ".".join(str(x)[:80] for x in item["loc"]), "reason": item["type"]}
                           for item in error.errors(include_input=False, include_url=False)[:8]],
                **({"action": action, "required_fields": contract.model_json_schema().get("required", []),
                    "schema_query": {"action": "describe", "args": {"for_action": action}}} if contract else {})}
    if isinstance(error, KeyError):
        return {"ok": False, "error": "missing_presentation_argument", "field": str(error.args[0])[:80],
                "message": "缺少操作参数；describe列出了各action的参数形状。"}
    if isinstance(error, ValueError):
        message = str(error)[:600]
        conflict = "state changed" in message
        return {"ok": False, "error": "state_changed" if conflict else "invalid_presentation_operation",
                "message": message, "recovery": "inspect当前状态后再决定，勿盲目重试。" if conflict else "按具体诊断修正，必要时describe核对接口。"}
    return {"ok": False, "error": "presentation_unavailable",
            "message": f"展示流程内部错误（{type(error).__name__}）：{str(error)[:200]}；请按消息修正参数或页面，勿更换工具绕过。"}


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
    contract = ACTION_ARGUMENTS.get(action)
    if contract is None:
        raise ValueError("unknown presentation operation")
    if action in {"prepare", "status", "cancel", "validate", "commit"} and set(args) - set(DraftArguments.model_fields):
        raise ValueError("unexpected draft arguments; checks/files/manifest belong to draft, not prepare/validate/status")
    args = contract.model_validate(args).model_dump(exclude_unset=True)
    service = get_presentations()
    results = ResultStore(service.data_root)
    if action == "describe":
        if args.get("for_action"):
            selected = args["for_action"]
            return {"ok": True, "action": selected, "argument_schema": ACTION_ARGUMENTS[selected].model_json_schema(),
                    "usage": "调用presentation(action=返回的action,args=符合argument_schema的对象)。ID与版本取实际回执。"}
        from tlb_agent.skills_loader import load_builtin_skill_prompt
        guidance = load_builtin_skill_prompt(AUTHORING_SKILL)
        if not guidance:
            raise RuntimeError("bundled presentation authoring skill unavailable")
        return {"ok": True, "guidance": guidance,
                "skill": {"id": AUTHORING_SKILL, "source": "builtin"}, "draft_schema": Draft.model_json_schema(),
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
                               "link": "{title,url}", "open_link": "{result_id,revision}"},
                "schema_query": {"action": "describe", "args": {"for_action": "act"}}}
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
