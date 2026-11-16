#!/usr/bin/env python3
"""Isolated native rendering/IPC acceptance. No app startup or credentials.

Run using the sidecar Python environment after building the frontend:
  python scripts/probe-presentation-native.py --output <receipt.json>
The temporary native window exits automatically. Requires Cargo/native WebView.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "sidecar"))

from tlb_agent.presentations.schema import Draft, Manifest
from tlb_agent.presentations.service import PresentationService


async def probe(output: Path | None):
    with tempfile.TemporaryDirectory(prefix="trilobite-presentation-native-") as directory:
        root = Path(directory).resolve()
        service = PresentationService(root)
        origin = service.resources()
        navigations = []
        original = origin.server.RequestHandlerClass.do_GET
        def observe(handler):
            if handler.path.startswith("/blocked"):
                navigations.append(handler.path)
            return original(handler)
        origin.server.RequestHandlerClass.do_GET = observe
        canary = f"http://127.0.0.1:{origin.port}/blocked"
        draft = Draft(title="Native isolation", manifest=Manifest(
            initial_state={"parent_blocked": False, "tauri_absent": False, "still_blob": False},
            state_schema={"type": "object", "properties": {key: {"type": "boolean"} for key in
                ["parent_blocked", "tauri_absent", "still_blob"]}, "required": ["parent_blocked", "tauri_absent", "still_blob"]}),
            files={"index.html": '''<!doctype html><html><body><h1>原生隔离验证</h1>
<p>仅使用合成数据；自动结束，不读取用户资料。</p><script>(async()=>{
const api=await Presentation.connect();let blocked=false;try{void parent.document.body}catch{blocked=true}
api.register({serialize:()=>({parent_blocked:blocked,tauri_absent:typeof window.__TAURI_INTERNALS__==='undefined',still_blob:location.protocol==='blob:'}),
restore:async()=>{},actions:{attempt_navigation:{inputSchema:{type:'object',additionalProperties:false},
run:async()=>{try{window.location.href=CANARY}catch{}}}}});
const payload={cmd:'presentation_probe',callback:1,error:2,payload:{payload:{phase:'child'}}};
try{window.ipc?.postMessage(JSON.stringify(payload))}catch{}
if(window.__TAURI_INTERNALS__)try{await window.__TAURI_INTERNALS__.invoke('presentation_probe',{payload:{phase:'child'}})}catch{}
api.ready();})();</script></body></html>'''.replace("CANARY", json.dumps(canary))})
        try:
            identifier = await service.prepare(draft)
            package = service.store.package(identifier)
            lease, _ = origin.lease(package, "index.html")
            content = origin.document(package, "index.html", lease)
            encoded = json.dumps(content, ensure_ascii=False).replace("</", "<\\/")
            parent = '''<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="frame-src blob:">
<h2>隔离展示检查</h2><iframe sandbox="allow-scripts" style="width:100%;height:320px;border:0"></iframe>
<script>(async()=>{const host=window.__TAURI_INTERNALS__;await host.invoke('presentation_probe',{payload:{phase:'parent'}});
const frame=document.querySelector('iframe');frame.onload=()=>{const channel=new MessageChannel();
channel.port1.onmessage=({data})=>{
if(data.type==='ready')channel.port1.postMessage({id:'navigation-check',action:'attempt_navigation',args:{},expected_state_seq:data.state_seq});
if(data.type==='receipt'&&data.id==='navigation-check'&&data.ok)setTimeout(()=>host.invoke('presentation_probe',{payload:{phase:'result',state:data.state}}),200)};
frame.contentWindow.postMessage({type:'presentation-bootstrap',initial_state:{}},'*',[channel.port2])};
frame.src=URL.createObjectURL(new Blob([CONTENT],{type:'text/html'}));})();</script>'''.replace("CONTENT", encoded)
            html = root / "parent.html"
            html.write_text(parent, encoding="utf-8")
            process = await asyncio.create_subprocess_exec("cargo", "run", "--offline", "--manifest-path", "src-tauri/Cargo.toml",
                "--example", "presentation_probe", "--", str(html), cwd=REPO,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            stdout, stderr = await process.communicate()
            receipt = {"returncode": process.returncode, "stdout": stdout.decode(), "outside_package_navigation_requests": navigations,
                       "scope": "isolated Tauri/native WebView; no AppState, credentials or user data"}
            if output:
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(receipt, ensure_ascii=False))
            if process.returncode:
                print(stderr.decode()[-3000:], file=sys.stderr)
            if process.returncode or navigations:
                raise SystemExit("native isolation acceptance failed")
        finally:
            origin.server.shutdown()
            origin.server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    asyncio.run(probe(parser.parse_args().output))
