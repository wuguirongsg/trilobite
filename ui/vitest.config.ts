import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";

if (typeof (globalThis as any).window === "undefined") {
  (globalThis as any).window = globalThis;
}

// 仅用于单元测试：复用 React 插件以支持 TSX，默认 node 环境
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
  test: {
    environment: "node",
    include: ["src/**/*.{test,spec}.{ts,tsx}"],
    server: {
      deps: {
        inline: ["recharts", "leaflet"],
      },
    },
  },
});
