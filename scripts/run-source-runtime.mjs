#!/usr/bin/env node

import { spawn } from "node:child_process";
import { existsSync, mkdirSync, realpathSync } from "node:fs";
import { createServer as createHttpServer } from "node:http";
import { homedir } from "node:os";
import { dirname, isAbsolute, join, resolve } from "node:path";
import process from "node:process";
import { fileURLToPath, pathToFileURL } from "node:url";

const SCRIPT_DIR = dirname(fileURLToPath(import.meta.url));
const DEFAULT_SOURCE_ROOT = resolve(SCRIPT_DIR, "..");

function usage() {
  return `Usage: node scripts/run-source-runtime.mjs [options]

Starts one isolated source runtime using a precompiled Rust host. Vite binds an
OS-assigned loopback port, so baseline and candidate generations can run at the
same time without sharing UI ports or data directories.

Options:
  --source-root <path>   Generation source root (default: repository root)
  --host <path>          Precompiled source-runtime host
                         (default: target/release/inknote-tauri[.exe])
  --instance <id>        Safe instance id (default: candidate-<pid>)
  --data-dir <path>      Isolated data root
                         (default: ~/.trilobite/evolution/instances/<id>)
  --probe                Start Vite, print its allocated port, then exit
  --help                 Show this message
`;
}

function parseArgs(argv) {
  const values = {};
  for (let index = 0; index < argv.length; index += 1) {
    const argument = argv[index];
    // pnpm may forward its conventional separator to the child script.
    if (argument === "--") continue;
    if (argument === "--help" || argument === "--probe") {
      values[argument.slice(2)] = true;
      continue;
    }
    if (!["--source-root", "--host", "--instance", "--data-dir"].includes(argument)) {
      throw new Error(`unknown option: ${argument}`);
    }
    const value = argv[index + 1];
    if (!value || value.startsWith("--")) {
      throw new Error(`${argument} requires a value`);
    }
    values[argument.slice(2)] = value;
    index += 1;
  }
  return values;
}

function safeInstanceId(value) {
  if (!/^[A-Za-z0-9_-]{1,80}$/.test(value)) {
    throw new Error("--instance must contain only ASCII letters, digits, '-' or '_'");
  }
  return value;
}

function absolutePath(value) {
  return isAbsolute(value) ? value : resolve(process.cwd(), value);
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help) {
    process.stdout.write(usage());
    return;
  }

  const sourceRoot = realpathSync(absolutePath(args["source-root"] ?? DEFAULT_SOURCE_ROOT));
  const instanceId = safeInstanceId(args.instance ?? `candidate-${process.pid}`);
  const executableName = process.platform === "win32" ? "inknote-tauri.exe" : "inknote-tauri";
  const host = absolutePath(
    args.host ?? join(DEFAULT_SOURCE_ROOT, "target", "release", executableName),
  );
  const dataDir = absolutePath(
    args["data-dir"] ?? join(homedir(), ".trilobite", "evolution", "instances", instanceId),
  );
  const uiRoot = join(sourceRoot, "ui");
  const viteEntry = join(uiRoot, "node_modules", "vite", "dist", "node", "index.js");

  const requiredFiles = [
    join(uiRoot, "package.json"),
    join(sourceRoot, "sidecar", "main.py"),
    viteEntry,
  ];
  if (!args.probe) requiredFiles.unshift(host);
  for (const required of requiredFiles) {
    if (!existsSync(required)) {
      throw new Error(`required source-runtime file is missing: ${required}`);
    }
  }
  mkdirSync(dataDir, { recursive: true });

  // Match `pnpm --filter ui dev`: Tailwind resolves relative content globs from
  // the process cwd, not from Vite's `root` option.
  process.chdir(uiRoot);
  const { createServer: createViteServer } = await import(pathToFileURL(viteEntry).href);
  let viteMiddleware = (_request, response) => {
    response.statusCode = 503;
    response.end("source runtime is starting");
  };
  const httpServer = createHttpServer((request, response) => {
    viteMiddleware(request, response, () => {
      response.statusCode = 404;
      response.end("not found");
    });
  });
  const vite = await createViteServer({
    root: uiRoot,
    configFile: join(uiRoot, "vite.config.ts"),
    clearScreen: false,
    appType: "spa",
    server: {
      middlewareMode: true,
      hmr: { server: httpServer },
    },
  });
  viteMiddleware = vite.middlewares;
  await new Promise((resolveListen, rejectListen) => {
    httpServer.once("error", rejectListen);
    httpServer.listen(0, "127.0.0.1", resolveListen);
  });
  const address = httpServer.address();
  if (!address || typeof address === "string") {
    httpServer.close();
    await vite.close();
    throw new Error("Vite did not report its allocated loopback port");
  }
  const uiUrl = `http://127.0.0.1:${address.port}/`;
  const closeUi = async () => {
    if (httpServer.listening) {
      await new Promise((resolveClose) => httpServer.close(resolveClose));
    }
    await vite.close();
  };

  try {
    const response = await fetch(uiUrl);
    if (!response.ok) {
      throw new Error(`source UI health check failed: HTTP ${response.status}`);
    }
    process.stdout.write(
      `[source-runtime] instance=${instanceId} ui=${uiUrl} data=${dataDir}\n`,
    );
    if (args.probe) return;

    const child = spawn(host, [], {
      cwd: sourceRoot,
      env: {
        ...process.env,
        TRILOBITE_INSTANCE_ID: instanceId,
        TRILOBITE_SOURCE_ROOT: sourceRoot,
        TRILOBITE_UI_URL: uiUrl,
        TRILOBITE_DATA_DIR: dataDir,
      },
      stdio: "inherit",
    });

    let stopping = false;
    const stop = (signal) => {
      if (stopping) return;
      stopping = true;
      if (!child.killed) child.kill(signal);
    };
    process.once("SIGINT", () => stop("SIGINT"));
    process.once("SIGTERM", () => stop("SIGTERM"));

    process.exitCode = await new Promise((resolveExit, rejectExit) => {
      child.once("error", rejectExit);
      child.once("exit", (code, signal) => {
        if (signal) resolveExit(1);
        else resolveExit(code ?? 1);
      });
    });
  } finally {
    await closeUi();
  }
}

main().catch((error) => {
  process.stderr.write(`[source-runtime] ${error.message}\n`);
  process.exitCode = 1;
});
