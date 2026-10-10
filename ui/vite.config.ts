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
        },
      },
    },
  };
});
