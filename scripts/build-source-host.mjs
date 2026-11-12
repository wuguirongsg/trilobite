#!/usr/bin/env node

import { spawn } from "node:child_process";
import process from "node:process";

// 默认构建只包含 local capability：外部 generation UI 通过自定义协议加载，
// 不需要给任意 loopback 页面开放 Tauri IPC。Vite HMR 是显式的实验性开发模式，
// 通过 `--dev-ui` 才注入 loopback remote 授权，且该构建不得用于晋升/正式代际。
const devUi = process.argv.includes("--dev-ui");

const capabilities = ["default", "voice-results"];
if (devUi) {
  capabilities.push({
    identifier: "source-runtime-loopback",
    description:
      "EXPERIMENTAL dev-only: allow a Vite HMR UI on an allocated loopback port to use Tauri IPC",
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
  });
  process.stderr.write(
    "[source-host] WARNING: building with --dev-ui grants Tauri IPC to any loopback page (experimental, not for promotion)\n",
  );
}

const tauriConfig = JSON.stringify({
  build: {
    frontendDist: "source-host-ui",
  },
  app: {
    security: {
      capabilities,
    },
  },
});

const child = spawn(
  "cargo",
  [
    "build",
    "-p",
    "tlb-tauri",
    "--release",
    "--features",
    "source-runtime",
    ...process.argv.slice(2).filter((argument) => argument !== "--dev-ui"),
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
