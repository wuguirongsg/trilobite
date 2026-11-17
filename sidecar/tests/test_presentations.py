import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path
import tarfile
import sqlite3

import httpx
import pytest

from tlb_agent.presentations.content import ContentOrigin
from tlb_agent.presentations.dependencies import DependencyCache, unpack
from tlb_agent.presentations.schema import Dependency, Draft, Manifest
from tlb_agent.presentations.service import PresentationService
from tlb_agent.voice.results import PresentMarkdown, ResultStore


def fixture_draft():
    schema = {"type": "object", "properties": {"a": {"type": "number", "minimum": -3, "maximum": 3}}, "required": ["a"]}
    return Draft(title="参数实验", manifest=Manifest(state_schema=schema, initial_state={"a": 1}), files={
        "index.html": '''<!doctype html><html><head><title>test</title></head><body><h1>参数实验</h1>
<label for="parameter">参数 a</label><input id="parameter" type="range" min="-3" max="3" value="1">
<output id="value"></output><svg width="400" height="200"><path id="curve" stroke="blue" fill="none"/></svg>
<script>(async()=>{const api=await Presentation.connect();let state={...api.initialState};
function render(){document.querySelector('#value').textContent=String(state.a);
document.querySelector('#parameter').value=state.a;
document.querySelector('#curve').setAttribute('d',Array.from({length:100},(_,i)=>(i?'L':'M')+i+' '+(state.a*i*i/100)).join(' '));}
api.register({serialize:()=>state,restore:async s=>{state={...s};render()},actions:{set_value:{
inputSchema:{type:'object',properties:{a:{type:'number',minimum:-3,maximum:3}},required:['a']},
run:async args=>{state={...args};render()}}}});
document.querySelector('#parameter').addEventListener('input',e=>{state.a=Number(e.target.value);render();api.changed()});
render();api.ready({summary:'ready'});})();</script></body></html>'''
    }, checks=[{"selector": "#curve", "svg_path": True}, {"selector": "#parameter", "fill": "2"},
               {"state": {"a": 2}}, {"action": "set_value", "args": {"a": -1}, "state": {"a": -1}}])


def test_registry_archive_is_pinned_and_rejects_links_and_traversal(tmp_path, monkeypatch):
    def archive(name, *, link=False):
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w:gz") as tar:
            member = tarfile.TarInfo(name)
            if link:
                member.type = tarfile.SYMTYPE
                member.linkname = "/private"
                tar.addfile(member)
            else:
                body = b"{}"
                member.size = len(body)
                tar.addfile(member, io.BytesIO(body))
        return output.getvalue()
    for raw in [archive("package/../../escape"), archive("package/link", link=True)]:
        with pytest.raises(ValueError):
            unpack(raw, tmp_path / "output")
    raw = archive("package/package.json")
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode()
    calls = []
    async def download(url, **kwargs):
        calls.append(url)
        if url.endswith("1.0.0"):
            return json.dumps({"name": "example", "version": "1.0.0", "dist": {
                "integrity": integrity, "tarball": "https://registry.npmjs.org/example/-/example-1.0.0.tgz"}}).encode()
        return raw
    monkeypatch.setattr("tlb_agent.presentations.dependencies.download", download)
    async def exercise():
        cache = DependencyCache(tmp_path / "cache")
        dependency = Dependency(package="example", version="1.0.0", assets=["package.json"])
        path, receipt = await cache.acquire(dependency)
        await cache.acquire(dependency)
        assert len(calls) == 2 and receipt["integrity"] == integrity
        (path / "package.json").write_text("tampered")
        with pytest.raises(ValueError, match="integrity"):
            await cache.acquire(dependency)
    asyncio.run(exercise())


def test_old_markdown_and_interactive_revisions_survive_restart(tmp_path):
    old = ResultStore(tmp_path)
    saved = old.present(PresentMarkdown(title="old", markdown="original"), thread_id="thread", turn_id="turn", operation="old")
    record = old.present(PresentMarkdown(title="interactive", markdown="summary"), thread_id="thread", turn_id="new", operation="new",
                         kind="presentation", payload={"package_id": "a" * 64})
    store = ResultStore(tmp_path)
    assert store.read(saved["result_id"], 1)["markdown"] == "original"
    assert store.read(record["result_id"], 1)["payload"]["package_id"] == "a" * 64
    assert {r["kind"] for r in store.history()} == {"markdown", "presentation"}
    store.delete(record["result_id"], 1)
    assert store.read(record["result_id"], 1)["payload"] == {}


def test_existing_v1_database_migrates_and_preserves_original_bytes(tmp_path):
    path = tmp_path / "voice/results.sqlite3"
    path.parent.mkdir()
    with sqlite3.connect(path) as connection:
        connection.executescript('''CREATE TABLE results(id TEXT PRIMARY KEY,latest INTEGER,deleted INTEGER);
        CREATE TABLE revisions(result_id TEXT,revision INTEGER,thread_id TEXT,turn_id TEXT,title TEXT,markdown TEXT,summary TEXT,
        created_at REAL,operation TEXT UNIQUE,fingerprint TEXT,PRIMARY KEY(result_id,revision));''')
        connection.execute("INSERT INTO results VALUES (?,1,0)", ("a" * 32,))
        connection.execute("INSERT INTO revisions VALUES (?,1,'thread','turn','旧文档','原始内容 π','摘要',1,'op','fingerprint')", ("a" * 32,))
    result = ResultStore(tmp_path).read("a" * 32, 1)
    assert result["markdown"] == "原始内容 π" and result["kind"] == "markdown"
    assert path.with_name("results.pre-presentations.sqlite3").is_file()


def test_broker_rejects_stale_state_deduplicates_actions_and_revokes_deleted_views(tmp_path, monkeypatch):
    from tlb_agent.presentations import service as module
    class Origin:
        def __init__(self): self.leases = {}
        def lease(self, path, entry):
            self.leases["a" * 64] = {}
            return "a" * 64, "http://127.0.0.1:1234/" + "a" * 64 + "/index.html"
        def revoke(self, key): self.leases.pop(key, None)
        def document(self, path, entry, key): return (path / entry).read_text(encoding="utf-8")
        def touch(self, key): return key in self.leases
    async def exercise():
        service = PresentationService(tmp_path)
        service.origin = Origin()
        monkeypatch.setitem(module._SERVICES, str(tmp_path), service)
        package = await service.prepare(fixture_draft())
        store = ResultStore(tmp_path)
        result = store.present(PresentMarkdown(title="experiment", markdown="summary"), thread_id="thread", turn_id="turn", operation="op",
                               kind="presentation", payload={"package_id": package})
        opened = service.open(result["result_id"], 1)
        key = opened["lease_id"]
        service.report(key, {"type": "ready", "state": {"a": 1}, "state_seq": 0,
                            "actions": {"set_value": fixture_draft().manifest.state_schema}})
        with pytest.raises(ValueError, match="state changed"):
            await service.act(result["result_id"], 1, "set_value", {"a": 2}, 4, "call")
        task = asyncio.create_task(service.act(result["result_id"], 1, "set_value", {"a": 2}, 0, "call"))
        await asyncio.sleep(0)
        assert len(service.instances[key]["commands"]) == 1
        service.report(key, {"type": "receipt", "id": "call", "ok": True, "state": {"a": 2}, "state_seq": 1})
        receipt = await task
        assert receipt["state"] == {"a": 2}
        assert await service.act(result["result_id"], 1, "set_value", {"a": 2}, 0, "call") == receipt
        with pytest.raises(ValueError, match="key changed"):
            await service.act(result["result_id"], 1, "set_value", {"a": -1}, 1, "call")
        service.report(key, {"type": "state", "state": {"a": -1}, "state_seq": 2})
        assert json.loads(service.checkpoint_path(result["result_id"], 1).read_text())["state"] == {"a": -1}
        store.delete(result["result_id"], 1)
        assert key not in service.instances and not service.origin.leases
        assert not service.checkpoint_path(result["result_id"], 1).exists()
        assert not (service.store.root / "packages" / package).exists()
    asyncio.run(exercise())


def test_unfinished_prepare_is_interrupted_after_service_restart(tmp_path):
    service = PresentationService(tmp_path)
    identifier = service.store.draft(fixture_draft(), "owner")
    service.set_job(identifier, status="preparing")
    assert PresentationService(tmp_path).job(identifier)["status"] == "interrupted"


def test_shutdown_cancels_jobs_and_closes_resource_origin(tmp_path, monkeypatch):
    from tlb_agent.presentations import service as module
    class Origin:
        closed = False
        def close(self): self.closed = True
    async def exercise():
        service = PresentationService(tmp_path)
        monkeypatch.setattr(module, "_SERVICES", {str(tmp_path): service})
        service.origin = Origin()
        task = asyncio.create_task(asyncio.Event().wait())
        service.tasks["pending"] = task
        await module.shutdown_presentations()
        assert task.cancelled() and not module._SERVICES and service.origin.closed
    asyncio.run(exercise())


def test_prepare_archives_resources_without_project_or_cwd(tmp_path, monkeypatch):
    async def exercise():
        service = PresentationService(tmp_path)
        draft = fixture_draft()
        identifier = service.store.draft(draft, "owner")
        with pytest.raises(ValueError, match="owner"):
            service.store.source(identifier, "other")
        package_id = await service.prepare(draft)
        package = service.store.package(package_id)
        html = (package / "index.html").read_text()
        assert html.startswith("<!doctype html>") and "<script>(async" not in html
        assert "__presentation/runtime.js" in html
        assert (package / "__presentation/inline-1.js").exists()
        (package / "index.html").write_text("tampered")
        with pytest.raises(ValueError, match="integrity"):
            service.store.package(package_id)
    asyncio.run(exercise())


@pytest.mark.skipif(not __import__("os").environ.get("TLB_PRESENTATION_BROWSER_TEST"), reason="explicit browser acceptance")
def test_real_browser_validate_dynamic_package_and_revoked_resources(tmp_path):
    async def exercise():
        service = PresentationService(tmp_path)
        package_id = await service.prepare(fixture_draft())
        evidence = await service.validate(package_id, fixture_draft().checks)
        assert evidence["state_roundtrip"] and evidence["checks"] == 4
        origin = service.resources()
        lease, url = origin.lease(service.store.package(package_id), "index.html")
        async with httpx.AsyncClient() as client:
            response = await client.get(url)
            assert response.status_code == 200
            assert "connect-src 'none'" in response.headers["content-security-policy"]
            origin.revoke(lease)
            assert (await client.get(url)).status_code == 404
        await asyncio.to_thread(origin.close)
        async with httpx.AsyncClient(trust_env=False) as client:
            with pytest.raises(httpx.ConnectError):
                await client.get(url)
    asyncio.run(exercise())


@pytest.mark.skipif(not __import__("os").environ.get("TLB_PRESENTATION_BROWSER_TEST"), reason="explicit browser acceptance")
def test_browser_svg_text_selectors_and_syntax_diagnostics(tmp_path):
    async def exercise():
        service = PresentationService(tmp_path)
        try:
            draft = fixture_draft()
            draft.files["index.html"] = draft.files["index.html"].replace('<path id="curve"', '<text>A</text><text>O</text><path id="curve"')
            draft.checks += [{"selector": "svg text", "text": "O"}]
            identifier = await service.prepare(draft)
            assert (await service.validate(identifier, draft.checks))["checks"] == 5
            broken = Draft(title="broken", manifest=Manifest(), files={"index.html":
                '<!doctype html><html><body><h1>test</h1><script>const api = await Presentation.connect();</script></body></html>'})
            identifier = await service.prepare(broken)
            import time
            started = time.monotonic()
            with pytest.raises(ValueError, match="preview errors") as failure:
                await service.validate(identifier, [])
            assert "await" in str(failure.value).lower() and time.monotonic() - started < 8
        finally:
            if service.origin: await asyncio.to_thread(service.origin.close)
    asyncio.run(exercise())
