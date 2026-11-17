from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid

from .content import ContentOrigin, prepare_html
from .dependencies import DependencyCache
from .schema import Draft, check_schema, json_value
from .store import PackageStore, atomic_json


class PresentationService:
    def __init__(self, root: Path):
        self.store = PackageStore(root)
        self.data_root = root
        self.tasks = {}
        self.locks = {}
        self.origin = None
        self.instances = {}

    def resources(self):
        if self.origin is None:
            self.origin = ContentOrigin()
        return self.origin

    def job(self, identifier):
        path = self.store.draft_path(identifier) / "job.json"
        if not path.exists():
            return {"status": "draft", "draft_id": identifier}
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["status"] in {"preparing", "validating"} and identifier not in self.tasks:
            data.update(status="interrupted", error="preparation_interrupted")
            atomic_json(path, data)
        return {"draft_id": identifier, **data}

    def set_job(self, identifier, **value):
        atomic_json(self.store.draft_path(identifier) / "job.json", value)

    def start(self, identifier, owner, *, validate=False):
        self.store.source(identifier, owner)
        current = self.job(identifier)
        if identifier not in self.tasks and (validate or current["status"] not in {"prepared", "validated"}):
            if validate and current["status"] not in {"prepared", "validated"}:
                raise ValueError("prepare package first")
            self.set_job(identifier, status="validating" if validate else "preparing", **(
                {"package_id": current["package_id"]} if validate else {}))
            self.tasks[identifier] = asyncio.create_task(self._job(identifier, validate=validate))
        return self.job(identifier)

    async def _job(self, identifier, *, validate):
        try:
            async with asyncio.timeout(300):
                if validate:
                    package_id = self.job(identifier)["package_id"]
                    evidence = await self.validate(package_id, self.store.source(identifier).checks)
                    self.set_job(identifier, status="validated", package_id=package_id, evidence=evidence)
                else:
                    package_id = await self.prepare(self.store.source(identifier))
                    self.set_job(identifier, status="prepared", package_id=package_id)
        except asyncio.CancelledError:
            self.set_job(identifier, status="cancelled")
            raise
        except Exception as error:
            self.set_job(identifier, status="failed", error=str(error)[:1600])
        finally:
            self.tasks.pop(identifier, None)

    async def prepare(self, draft: Draft):
        root = self.store.root
        root.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(dir=root))
        try:
            for name, content in draft.files.items():
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            assets = Path(__file__).parent / "assets"
            shutil.copytree(assets, stage / "__presentation")
            prepare_html(stage, draft.manifest.entry)
            receipts = []
            if draft.manifest.build_mode == "static-assets":
                cache = DependencyCache(root / "dependency-cache")
                for dep in draft.manifest.dependencies:
                    if not dep.assets:
                        raise ValueError("static dependencies must list browser assets")
                    key = f"{dep.package}@{dep.version}"
                    async with self.locks.setdefault(key, asyncio.Lock()):
                        directory, receipt = await cache.acquire(dep)
                        target = stage / "deps" / dep.package
                        shutil.copytree(directory, target)
                    receipts.append(receipt)
                atomic_json(stage / "lock.json", receipts)
            else:
                from .builder import bundle
                html = (stage / draft.manifest.entry).read_text(encoding="utf-8")
                scripts = re.findall(r'<script\b[^>]*\bsrc=["\']([^"\']+)["\']', html, flags=re.I)
                scripts = [s for s in scripts if s != "__presentation/runtime.js"]
                async with self.locks.setdefault("toolchain", asyncio.Lock()):
                    await bundle(root, stage, draft.manifest.dependencies, scripts)
            atomic_json(stage / "manifest.json", draft.manifest.model_dump())
            return self.store.publish(stage)
        finally:
            if stage.exists():
                shutil.rmtree(stage)

    async def validate(self, identifier, checks):
        from playwright.async_api import async_playwright

        package = self.store.package(identifier)
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        lease, url = self.resources().lease(package, manifest["entry"])
        errors, external = [], []
        try:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch()
                try:
                    context = await browser.new_context(viewport={"width": 1200, "height": 800})
                    async def route(request):
                        if request.request.url.startswith(url.rsplit("/", 1)[0] + "/"):
                            await request.continue_()
                        else:
                            external.append(request.request.url[:200])
                            await request.abort()
                    await context.route("**/*", route)
                    page = await context.new_page()
                    page.set_default_timeout(5000)
                    page.on("pageerror", lambda error: errors.append(str(error)[:500]))
                    page.on("console", lambda message: errors.append(message.text[:500]) if message.type == "error" else None)
                    await page.set_content('<meta http-equiv="Content-Security-Policy" content="frame-src blob:"><iframe title="preview" sandbox="allow-scripts" style="width:100%;height:740px;border:0"></iframe>')
                    document = self.resources().document(package, manifest["entry"], lease)
                    await page.evaluate("""({html,initial})=>{
                      window.preview={ready:false,pending:{},seq:0,serial:0};
                      window.command=(action,args={},expected_state_seq=window.preview.seq)=>new Promise((resolve,reject)=>{
                        const id=String(++window.preview.serial);const timer=setTimeout(()=>reject(Error('preview_timeout')),5000);
                        window.preview.pending[id]=r=>{clearTimeout(timer);r.ok?resolve(r):reject(Error(r.error))};
                        window.preview.port.postMessage({id,action,args,expected_state_seq});
                      });
                      const frame=document.querySelector('iframe');frame.onload=()=>{
                        const channel=new MessageChannel();window.preview.port=channel.port1;
                        channel.port1.onmessage=({data})=>{
                          if(data.type==='ready'){window.preview.ready=true;window.preview.seq=data.state_seq;window.preview.actions=data.actions}
                          if(data.type==='state')window.preview.seq=data.state_seq;
                          if(data.type==='receipt'){if(data.state_seq!==undefined)window.preview.seq=data.state_seq;
                            window.preview.pending[data.id]?.(data);delete window.preview.pending[data.id]}
                        };
                        frame.contentWindow.postMessage({type:'presentation-bootstrap',initial_state:initial},'*',[channel.port2]);
                      };window.preview.url=URL.createObjectURL(new Blob([html],{type:'text/html'}));frame.src=window.preview.url;
                    }""", {"html": document, "initial": manifest["initial_state"]})
                    async def wait_ready():
                        deadline = time.monotonic() + 15
                        while time.monotonic() < deadline:
                            if errors or external:
                                raise ValueError("preview errors: " + json.dumps({"errors": errors, "external": external})[:1200])
                            if await page.evaluate("window.preview.ready"):
                                return
                            await asyncio.sleep(.1)
                        raise ValueError("presentation_not_ready: await Presentation.connect(), register serialize/restore/actions, then api.ready(); top-level await requires script type=module")
                    await wait_ready()
                    snapshot = await page.evaluate("window.command('inspect')")
                    check_schema(manifest["state_schema"], snapshot["state"])
                    frame = page.frame_locator("iframe")
                    if not await frame.locator("body").inner_text():
                        raise ValueError("empty presentation")
                    for check in checks:
                        if set(check) - {"action", "args", "selector", "fill", "click", "text", "svg_path", "state"}:
                            raise ValueError("unsupported presentation check")
                        if "action" in check:
                            schema = snapshot["actions"].get(check["action"])
                            if schema is None:
                                raise ValueError("validation action unavailable")
                            check_schema(schema, check.get("args", {}))
                            await page.evaluate("p=>window.command(p.action,p.args)", check)
                        if "selector" in check:
                            node = frame.locator(check["selector"])
                            await node.first.wait_for(state="attached")
                            if "fill" in check:
                                await node.fill(str(check["fill"]))
                            if check.get("click"):
                                await node.click()
                            if "text" in check and str(check["text"]) not in "\n".join(await node.all_text_contents()):
                                raise ValueError("validation text mismatch")
                            if check.get("svg_path") and len(await node.get_attribute("d") or "") < 100:
                                raise ValueError("plot path empty: svg_path requires an actual SVG path with a nonempty d; for SVG line/text use selector or text checks")
                        if "state" in check:
                            current = await page.evaluate("window.command('inspect')")
                            check_schema(manifest["state_schema"], current["state"])
                            if any(current["state"].get(k) != v for k, v in check["state"].items()):
                                raise ValueError("validation state mismatch")
                    snapshot = await page.evaluate("window.command('inspect')")
                    check_schema(manifest["state_schema"], snapshot["state"])
                    await page.evaluate("""() => {
                        window.preview.ready=false;
                        window.preview.port.close();
                        document.querySelector('iframe').src = window.preview.url;
                    }""")
                    await wait_ready()
                    await page.evaluate("state=>window.command('restore',state)", snapshot["state"])
                    restored = await page.evaluate("window.command('inspect')")
                    if restored["state"] != snapshot["state"]:
                        raise ValueError("state roundtrip mismatch")
                    # Save evidence outside immutable package; bind it to its hash.
                    output = self.store.root / "validation" / identifier
                    output.mkdir(parents=True, exist_ok=True)
                    await page.screenshot(path=str(output / "desktop.png"))
                    await page.set_viewport_size({"width": 640, "height": 800})
                    await page.screenshot(path=str(output / "compact.png"))
                    if errors or external:
                        raise ValueError("preview errors: " + json.dumps({"errors": errors, "external": external})[:1000])
                    evidence = {"package_id": identifier, "checked_at": time.time(), "checks": len(checks),
                                "console_errors": 0, "external_requests": 0, "state_roundtrip": True,
                                "screenshots": ["desktop.png", "compact.png"]}
                    atomic_json(output / "receipt.json", evidence)
                    return evidence
                finally:
                    await browser.close()
        finally:
            self.resources().revoke(lease)

    def open(self, result_id, revision, display_request_id=""):
        from tlb_agent.voice.results import ResultStore
        for old_key, old in list(self.instances.items()):
            if time.monotonic() - old["last_seen"] > 60:
                self.close(old_key)
        result = ResultStore(self.data_root).read(result_id, revision)
        if result["status"] != "saved" or result["kind"] != "presentation":
            raise ValueError("interactive result unavailable")
        package_id = result["payload"]["package_id"]
        package = self.store.package(package_id)
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
        lease, url = self.resources().lease(package, manifest["entry"])
        instance = {"result_id": result_id, "revision": revision, "package_id": package_id,
                    "display_request_id": display_request_id, "created_at": time.monotonic(), "last_seen": time.monotonic(),
                    "commands": [], "pending": {}, "completed": {}, "state_seq": -1,
                    "ready": False, "manifest": manifest, "actions": {}}
        self.instances[lease] = instance
        checkpoint = self.checkpoint_path(result_id, revision)
        return {"lease_id": lease, "url": url, "html": self.resources().document(package, manifest["entry"], lease),
                "initial_state": manifest["initial_state"],
                "checkpoint": json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint.exists() else None}

    def checkpoint_path(self, result_id, revision):
        return self.store.root / "checkpoints" / f"{result_id}-{revision}.json"

    def instance(self, lease):
        from tlb_agent.voice.results import ResultStore
        value = self.instances.get(lease)
        if not value or not self.resources().touch(lease):
            raise ValueError("presentation instance expired")
        result = ResultStore(self.data_root).read(value["result_id"], value["revision"])
        if result["status"] != "saved":
            self.close(lease)
            raise ValueError("presentation deleted")
        value["last_seen"] = time.monotonic()
        return value

    def close(self, lease):
        self.resources().revoke(lease)
        value = self.instances.pop(lease, None)
        if value:
            for future in value["pending"].values():
                if not future.done():
                    future.set_result({"ok": False, "error": "presentation_closed"})
        return {"closed": True}

    def report(self, lease, message):
        value = self.instance(lease)
        json_value(message)
        kind = message.get("type")
        if kind in {"ready", "state"} or kind == "receipt" and message.get("ok") and "state" in message:
            state, seq = message.get("state"), message.get("state_seq")
            check_schema(value["manifest"]["state_schema"], state)
            if type(seq) is not int or seq < value["state_seq"]:
                raise ValueError("stale state receipt")
            value.update(state=state, state_seq=seq)
            if kind == "ready":
                actions = message.get("actions", {})
                if not isinstance(actions, dict) or len(actions) > 30 or any(
                    not re.fullmatch(r"[a-z][a-z0-9_]{0,59}", name) or name in {"theme", "restore", "inspect", "suspend", "dispose", "cancel"}
                    for name in actions):
                    raise ValueError("invalid action registry")
                value.update(ready=True, actions=actions)
            elif kind == "state":
                atomic_json(self.checkpoint_path(value["result_id"], value["revision"]),
                            {"state": state, "saved_at": time.time(), "schema_version": value["manifest"]["state_schema_version"]})
        if kind == "receipt":
            request_id = message.get("id")
            future = value["pending"].get(request_id)
            if future is not None and not future.done():
                future.set_result(message)
            if request_id in value["completed"]:
                fingerprint, _ = value["completed"][request_id]
                value["completed"][request_id] = (fingerprint, message)
        return {"accepted": True}

    async def act(self, result_id, revision, operation, args, expected_state_seq, request_id):
        if not isinstance(request_id, str) or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,120}", request_id):
            raise ValueError("invalid operation identity")
        candidates = [(lease, v) for lease, v in self.instances.items()
                      if v["result_id"] == result_id and v["revision"] == revision and v["ready"]
                      and time.monotonic() - v["last_seen"] < 10]
        if not candidates:
            raise ValueError("open one active presentation instance first")
        lease, value = max(candidates, key=lambda item: item[1]["created_at"])
        self.instance(lease)
        fingerprint = hashlib.sha256(json.dumps([operation, args, expected_state_seq], sort_keys=True).encode()).hexdigest()
        if request_id in value["completed"]:
            old, result = value["completed"][request_id]
            if old != fingerprint:
                raise ValueError("operation key changed")
            return result
        if operation == "inspect":
            return {"ok": True, "state": value.get("state", {}), "state_seq": value["state_seq"], "actions": value["actions"]}
        if expected_state_seq != value["state_seq"]:
            raise ValueError("state changed; inspect before acting")
        if type(expected_state_seq) is not int:
            raise ValueError("integer state sequence required")
        check_schema(value["actions"].get(operation, {}), args)
        if request_id in value["pending"]:
            raise ValueError("operation receipt pending; inspect before retry")
        if any(not item.done() for item in value["pending"].values()):
            raise ValueError("presentation operation pending")
        future = asyncio.get_running_loop().create_future()
        value["pending"][request_id] = future
        value["commands"].append({"id": request_id, "action": operation, "args": args, "expected_state_seq": expected_state_seq})
        try:
            async with asyncio.timeout(12):
                result = await asyncio.shield(future)
        except asyncio.CancelledError:
            queued = next((item for item in value["commands"] if item["id"] == request_id), None)
            if queued:
                value["commands"].remove(queued)
                future.cancel()
            else:
                value["commands"].append({"id": f"cancel-{request_id}", "action": "cancel", "args": {"request_id": request_id}})
            value["completed"][request_id] = (fingerprint, {"ok": False, "error": "cancelled", "execution_known": bool(queued)})
            raise
        except TimeoutError:
            result = {"ok": False, "error": "receipt_unknown", "submission_status": "unknown"}
        value["completed"][request_id] = (fingerprint, result)
        return result


_SERVICES = {}


async def shutdown_presentations():
    services = list(_SERVICES.values())
    _SERVICES.clear()
    tasks = [task for service in services for task in service.tasks.values()]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    for service in services:
        for lease in list(service.instances):
            service.close(lease)
        if service.origin is not None:
            await asyncio.to_thread(service.origin.close)


def get_presentations():
    from tlb_agent.core.paths import data_root
    root = data_root()
    if str(root) not in _SERVICES:
        _SERVICES[str(root)] = PresentationService(root)
    return _SERVICES[str(root)]


def remove_deleted_result(root: Path, result_id: str, packages: set[str]):
    """Revoke live views immediately; reclaim only packages with no live refs."""
    service = _SERVICES.get(str(root))
    if service:
        for lease, value in list(service.instances.items()):
            if value["result_id"] == result_id:
                service.close(lease)
    directory = root / "presentations"
    for checkpoint in (directory / "checkpoints").glob(f"{result_id}-*.json"):
        checkpoint.unlink(missing_ok=True)
    from tlb_agent.voice.results import ResultStore
    store = ResultStore(root)
    with store._connect() as connection:
        live = set()
        for row in connection.execute("SELECT v.payload FROM revisions v JOIN results r ON r.id=v.result_id WHERE r.deleted=0 AND v.kind='presentation'"):
            value = json.loads(row["payload"]).get("package_id")
            if value:
                live.add(value)
    # Prepared drafts can still be committed; keep their immutable packages.
    for job in (directory / "drafts").glob("*/job.json"):
        data = json.loads(job.read_text(encoding="utf-8"))
        if data.get("result_id") == result_id:
            shutil.rmtree(job.parent)
            continue
        value = data.get("package_id")
        if value:
            live.add(value)
    for identifier in packages:
        package = directory / "packages" / identifier
        if package.is_dir() and identifier not in live:
            shutil.rmtree(package)
            shutil.rmtree(directory / "validation" / package.name, ignore_errors=True)
