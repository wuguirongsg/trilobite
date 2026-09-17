import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const noWatch = mode === "no-watch";

  return {
    plugins: [react()],
    clearScreen: false,
    server: {
      port: 1420,
      strictPort: true,
      hmr: noWatch ? false : undefined,
      watch: noWatch
        ? null
        : {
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
  };
});
