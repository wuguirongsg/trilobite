import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileViewerRenderers } from "@file-viewer/vite-plugin";

export default defineConfig(({ mode }) => {
  const noWatch = mode === "no-watch";

  return {
    // file-viewer：自托管 worker/wasm/font 资源；只注册实际用到的格式线，
    // 避免把 iWork / Hangul / WordPerfect / OFD 等无关渲染器一并打进产物。
    plugins: [
      react(),
      fileViewerRenderers({
        copyAssets: true,
        formats: ["pdf", "docx", "docm", "xlsx", "xlsm", "pptx", "pptm"],
      }),
    ],
    clearScreen: false,
    optimizeDeps: {
      // e-virt-table 必须与 @file-viewer/renderer-spreadsheet 加载同一个模块实例：
      // 渲染器内部是 `import('e-virt-table/dist/index.es.js')`（深路径，直接取源码文件），
      // 若本包再被预打包成 deps/e-virt-table.js 就是两份构造器，原型补丁打不到真实表格
      // （表现为「复制选区」永远报 no_table）。exclude 后两边都走同一路径解析。
      // 生产构建无此问题（build 会去重成同一个 chunk）。
      exclude: ["e-virt-table"],
    },
    server: {
      port: 31420,
      strictPort: true,
      hmr: noWatch ? false : undefined,
      watch: noWatch
        ? null
        : {
            ignored: ["**/src-tauri/**"],
          },
    },
    envPrefix: ["VITE_", "TAURI_"],
    // generation UI 通过带 nonce 的自定义协议加载；相对资源路径才能保留该 nonce。
    base: "./",
    build: {
      target: ["es2021", "chrome100", "safari15"],
      minify: !process.env.TAURI_DEBUG ? "esbuild" : false,
      sourcemap: !!process.env.TAURI_DEBUG,
      rollupOptions: {
        input: {
          main: "index.html",
          "quick-capture": "quick-capture.html",
          companion: "companion.html",
          browser: "browser.html",
          terminal: "terminal.html",
        },
      },
    },
  };
});
