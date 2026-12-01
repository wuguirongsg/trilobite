import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

if (typeof (globalThis as any).window === "undefined") {
  (globalThis as any).window = globalThis;
}

// 仅用于单元测试：复用 React 插件以支持 TSX，默认 node 环境
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "node",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.{test,spec}.{ts,tsx}"],
  },
});
