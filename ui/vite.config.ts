import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const noWatch = mode === "no-watch";

  return {
    plugins: [react()],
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
        },
      },
    },
  };
});
