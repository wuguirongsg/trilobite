import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@inknote/plugin-chart": fileURLToPath(
        new URL("../plugins/chart/src/index.tsx", import.meta.url),
      ),
      "@inknote/plugin-excalidraw": fileURLToPath(
        new URL("../plugins/excalidraw/src/index.tsx", import.meta.url),
      ),
      "@inknote/plugin-map": fileURLToPath(
        new URL("../plugins/map/src/index.tsx", import.meta.url),
      ),
      "@inknote/plugin-host": fileURLToPath(new URL("./src/lib/plugin/host.ts", import.meta.url)),
      "@inknote/plugin-sdk": fileURLToPath(new URL("./src/lib/plugin/index.ts", import.meta.url)),
    },
  },
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
    watch: {
      ignored: ["**/src-tauri/**"],
    },
  },
  envPrefix: ["VITE_", "TAURI_"],
  build: {
    target: ["es2021", "chrome100", "safari15"],
    minify: !process.env.TAURI_DEBUG ? "esbuild" : false,
    sourcemap: !!process.env.TAURI_DEBUG,
    rollupOptions: {
      input: {
        main: "index.html",
        "quick-capture": "quick-capture.html",
      },
    },
  },
});
