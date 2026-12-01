import { defineConfig } from "vite";

const backend = "http://127.0.0.1:8000";
const proxy = {
  "/healthz": backend,
  "/readyz": backend,
  "/api": backend,
  "/docs": backend,
  "/openapi.json": backend,
};

export default defineConfig({
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy,
  },
  preview: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy,
  },
});
