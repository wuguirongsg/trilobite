"""Trusted browser bundler runner. Generated configs/plugins/scripts never run."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import tarfile
import tempfile
import zipfile

import httpx

from .dependencies import registry_url
from .schema import relative_path
from .store import atomic_json, digest_tree

# Infrastructure toolchain only. SHA-256 from the official Node release manifest.
NODE_VERSION = "22.20.0"
NODE_HASHES = {
    "darwin-arm64.tar.gz": "cc04a76a09f79290194c0646f48fec40354d88969bec467789a5d55dd097f949",
    "darwin-x64.tar.gz": "00df9c5df3e4ec6848c26b70fb47bf96492f342f4bed6b17f12d99b3a45eeecc",
    "linux-arm64.tar.gz": "4181609e03dcb9880e7e5bf956061ecc0503c77a480c6631d868cb1f65a2c7dd",
    "linux-x64.tar.gz": "eeaccb0378b79406f2208e8b37a62479c70595e20be6b659125eb77dd1ab2a29",
    "win-arm64.zip": "b12919e609b4fa1176ba8a155b49f761419a0c7cc97b42e6be09874a3f760ab6",
    "win-x64.zip": "bb819d6eb8f5bfda294bbc83a7e4ec6539da67c4233d54b0d655b9248b15e29d",
}


async def managed_node(root: Path):
    system = {"Darwin": "darwin", "Linux": "linux", "Windows": "win"}.get(platform.system())
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(platform.machine().lower())
    target = f"{system}-{arch}.{'zip' if system == 'win' else 'tar.gz'}"
    if target not in NODE_HASHES:
        raise ValueError("presentation toolchain platform unavailable")
    directory = root / f"node-{NODE_VERSION}-{system}-{arch}"
    receipt = directory / "integrity.json"
    if receipt.exists():
        if json.loads(receipt.read_text(encoding="utf-8")) != digest_tree(directory):
            raise ValueError("toolchain integrity failed")
    else:
        root.mkdir(parents=True, exist_ok=True)
        async with httpx.AsyncClient(timeout=90, follow_redirects=False, trust_env=False) as client:
            async with client.stream("GET", f"https://nodejs.org/download/release/v{NODE_VERSION}/node-v{NODE_VERSION}-{target}") as response:
                response.raise_for_status()
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 80 * 1024 * 1024:
                        raise ValueError("toolchain download limit")
        if hashlib.sha256(raw).hexdigest() != NODE_HASHES[target]:
            raise ValueError("toolchain download integrity failed")
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            stage = Path(scratch)
            if target.endswith("zip"):
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    if sum(x.file_size for x in archive.infolist()) > 300 * 1024 * 1024:
                        raise ValueError("toolchain archive limit")
                    for item in archive.infolist():
                        if item.is_dir():
                            continue
                        name = str(PurePosixPath(item.filename).relative_to(PurePosixPath(item.filename).parts[0]))
                        relative_path(name)
                        if (item.external_attr >> 16) & 0o170000 == 0o120000:
                            raise ValueError("toolchain symlink forbidden")
                        path = stage / name
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(archive.read(item))
            else:
                with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
                    if sum(x.size for x in archive.getmembers()) > 300 * 1024 * 1024:
                        raise ValueError("toolchain archive limit")
                    for item in archive.getmembers():
                        if not item.isfile():
                            continue  # No links are extracted or followed.
                        name = "/".join(PurePosixPath(item.name).parts[1:])
                        relative_path(name)
                        path = stage / name
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with archive.extractfile(item) as source, path.open("wb") as output:
                            shutil.copyfileobj(source, output)
            node = stage / ("node.exe" if system == "win" else "bin/node")
            node.chmod(0o700)
            atomic_json(stage / "integrity.json", digest_tree(stage))
            os.replace(stage, directory)
    node = directory / ("node.exe" if system == "win" else "bin/node")
    npm = directory / ("node_modules/npm/bin/npm-cli.js" if system == "win" else "lib/node_modules/npm/bin/npm-cli.js")
    return node, npm


async def run(argv, cwd: Path, environment: dict):
    job = None
    options = {"start_new_session": True} if os.name == "posix" else {}
    if os.name == "nt":
        import subprocess
        from tlb_agent.tools.windows_job import WindowsJob
        job = WindowsJob()
        options = {"creationflags": subprocess.CREATE_NO_WINDOW}
    process = await asyncio.create_subprocess_exec(*map(str, argv), cwd=cwd, env=environment,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        **options)
    if job:
        job.assign(process.pid)
    from tlb_agent.tools.shell_runtime import _stop_process_tree
    async def read():
        output = bytearray()
        while chunk := await process.stdout.read(8192):
            output.extend(chunk)
            if len(output) > 65536:
                raise ValueError("bundler diagnostic limit")
        return output
    async def guard():
        def measure():
            count = total = 0
            for path in cwd.rglob("*"):
                count += 1
                if path.is_symlink() and not path.resolve().is_relative_to(cwd):
                    raise ValueError("build symlink outside workspace")
                if path.is_file():
                    total += path.stat().st_size
                if count > 30000 or total > 384 * 1024 * 1024:
                    raise ValueError("presentation build resource limit")
        while process.returncode is None:
            await asyncio.to_thread(measure)
            await asyncio.sleep(.5)
    reader, limiter = asyncio.create_task(read()), asyncio.create_task(guard())
    try:
        async with asyncio.timeout(180):
            done, _ = await asyncio.wait({reader, limiter}, return_when=asyncio.FIRST_COMPLETED)
            if limiter in done:
                await limiter
            output = await reader
            await process.wait()
        if process.returncode:
            raise ValueError("browser build failed: " + output.decode(errors="replace")[-1500:])
        return output
    finally:
        limiter.cancel()
        if not reader.done():
            reader.cancel()
        await asyncio.gather(reader, limiter, return_exceptions=True)
        await _stop_process_tree(process, job)


async def bundle(root: Path, directory: Path, dependencies, scripts: list[str]):
    node, npm = await managed_node(root / "toolchains")
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        work = Path(scratch)
        config = work / "npmrc"
        config.write_text("registry=https://registry.npmjs.org/\nignore-scripts=true\naudit=false\nfund=false\n")
        environment = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR") if k in os.environ}
        environment.update(PATH=str(node.parent), NPM_CONFIG_USERCONFIG=str(config), NPM_CONFIG_GLOBALCONFIG=str(work / "emptyrc"),
                           NPM_CONFIG_CACHE=str(root / "npm-cache"), NPM_CONFIG_GIT=str(work / "git-disabled"))
        (work / "emptyrc").write_text("")
        atomic_json(work / "package.json", {"private": True, "dependencies":
            {**{d.package: d.version for d in dependencies}, "esbuild": "0.28.0"}})
        await run([node, npm, "install", "--package-lock-only", "--ignore-scripts", "--no-audit", "--no-fund"], work, environment)
        lock = json.loads((work / "package-lock.json").read_text(encoding="utf-8"))
        for name, item in lock.get("packages", {}).items():
            if name:
                registry_url(item.get("resolved", ""))
                if item.get("link") or not item.get("integrity", "").startswith("sha512-"):
                    raise ValueError("unsupported transitive dependency")
        await run([node, npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], work, environment)
        # esbuild's optional platform binary is installed without postinstall; the
        # trusted JS entry locates it directly. No user-supplied build config runs.
        runner = work / "runner.cjs"
        runner.write_text(r'''
const esbuild = require('esbuild');
const fs = require('node:fs');
const path = require('node:path');
const root = process.cwd();
const roots = [path.join(root, 'source'), path.join(root, 'node_modules')];
const allowed = value => roots.some(base => value === base || value.startsWith(base + path.sep));
esbuild.build({entryPoints:[process.argv[2]],absWorkingDir:path.join(root,'source'),
  outfile:process.argv[3],write:false,bundle:true,minify:true,platform:'browser',format:'esm',target:'es2022',
  conditions:['production'],define:{'process.env.NODE_ENV':'"production"','process.env.IS_PREACT':'false'},
  tsconfigRaw:{compilerOptions:{}},
  loader:{'.wasm':'file','.png':'file','.woff':'file','.woff2':'file','.ttf':'file'},plugins:[{name:'package-boundary',setup(build){
    build.onResolve({filter:/.*/},async args=>{
      if(args.pluginData?.boundaryChecked)return;
      if(args.kind==='url-token' && /^data:image\/(png|svg\+xml|webp|jpeg|gif)[;,]/i.test(args.path))
        return {path:args.path, external:true};
      const resolved=await build.resolve(args.path,{kind:args.kind,resolveDir:args.resolveDir,
        pluginData:{boundaryChecked:true}});
      if(resolved.errors.length)return {errors:resolved.errors};
      if(resolved.external || !resolved.path || resolved.namespace !== 'file')
        return {errors:[{text:'Only package-local browser imports are supported'}]};
      const real=fs.realpathSync(resolved.path);
      if(!allowed(real))return {errors:[{text:'Import outside presentation package denied'}]};
      return {path:real};
    });
  }}]
}).then(({outputFiles})=>{
  for(const file of outputFiles){
    if(file.path !== process.argv[3] && fs.existsSync(file.path) &&
        !fs.readFileSync(file.path).equals(Buffer.from(file.contents)))
      throw Error('Browser build would overwrite an existing resource: '+path.basename(file.path));
  }
  for(const file of outputFiles) fs.writeFileSync(file.path, file.contents);
  process.stdout.write(JSON.stringify(outputFiles.filter(file=>file.path.endsWith('.css')).map(file=>file.path)));
}).catch(error=>{if(!error.errors) process.stderr.write(error.message);process.exitCode=1});
''', encoding="utf-8")
        licenses = directory / "__presentation" / "licenses"
        for package_name in lock.get("packages", {}):
            if not package_name:
                continue
            package = work / package_name
            if not package.exists():  # Optional binaries for other platforms.
                continue
            if not package.resolve().is_relative_to(work):
                raise ValueError("package path outside build directory")
            for file in package.iterdir():
                if file.is_file() and file.name.lower().startswith(("license", "copying", "copyright")):
                    target = licenses / package_name / file.name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(file, target)
        for path in directory.rglob("*"):
            if path.is_file():
                target = work / "source" / path.relative_to(directory)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        # ESM resolution ascends source/ -> work/node_modules; never the project.
        styles = []
        for script in scripts:
            relative_path(script) if not script.startswith("__presentation/") else relative_path(script.removeprefix("__presentation/"))
            metadata = await run([node, runner, work / "source" / script, directory / script], work, environment)
            styles.extend(Path(path).relative_to(directory).as_posix() for path in json.loads(metadata))
        for dependency in dependencies:
            package = (work / "node_modules" / dependency.package).resolve()
            for asset in dependency.assets:
                source = package / asset
                if not source.exists() or not source.resolve().is_relative_to(package):
                    raise ValueError("declared browser asset unavailable")
                for item in (source.rglob("*") if source.is_dir() else [source]):
                    if item.is_symlink() or not item.resolve().is_relative_to(package):
                        raise ValueError("invalid browser asset path")
                    if item.is_file():
                        target = directory / "deps" / dependency.package / item.relative_to(package)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(item, target)
        atomic_json(directory / "lock.json", lock)
        return list(dict.fromkeys(styles))
