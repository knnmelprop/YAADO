import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

// For `npm run dev`: the link that `yaado --no-browser` printed, with its token.
const address = loadEnv("development", ".", "YAADO").YAADO_URL;
const server = address ? new URL(address) : undefined;

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../static",
    emptyOutDir: true,
    license: { fileName: "licenses.md" },
    chunkSizeWarningLimit: 1500,
  },
  server: {
    proxy: server && {
      "/api": {
        target: server.origin,
        changeOrigin: true,
        ws: true,
        headers: {
          origin: server.origin,
          "x-yaado-token": server.searchParams.get("token") ?? "",
        },
      },
    },
  },
  test: { environment: "jsdom", setupFiles: "src/test/setup.ts" },
});
