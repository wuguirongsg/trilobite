#!/usr/bin/env node

import { spawn } from "node:child_process";
import process from "node:process";

const tauriConfig = JSON.stringify({
  build: {
    frontendDist: "source-host-ui",
  },
  app: {
    security: {
      capabilities: [
        "default",
        {
          identifier: "source-runtime-loopback",
          description: "Allow source-runtime UI generations on allocated loopback ports",
          windows: ["main", "quick-capture"],
          remote: {
            urls: ["http://127.0.0.1:*", "http://localhost:*"],
          },
          permissions: [
            "dialog:default",
            "shell:allow-open",
            "core:event:default",
            "core:window:allow-start-dragging",
            "core:window:allow-minimize",
            "core:window:allow-toggle-maximize",
            "core:window:allow-close",
            "core:window:allow-hide",
            "clipboard-manager:allow-write-text",
            "clipboard-manager:allow-write-html",
          ],
        },
      ],
    },
  },
});

const child = spawn(
  "cargo",
  [
    "build",
    "-p",
    "inknote-tauri",
    "--release",
    "--features",
    "source-runtime",
    ...process.argv.slice(2),
  ],
  {
    env: { ...process.env, TAURI_CONFIG: tauriConfig },
    stdio: "inherit",
  },
);

child.once("error", (error) => {
  process.stderr.write(`[source-host] failed to start Cargo: ${error.message}\n`);
  process.exitCode = 1;
});
child.once("exit", (code, signal) => {
  process.exitCode = signal ? 1 : (code ?? 1);
});
