import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const apiPort =
    loadEnv(mode, ".", "REIP_LOCAL_").REIP_LOCAL_API_PORT ?? "8000";
  if (
    !/^[0-9]{1,5}$/.test(apiPort) ||
    Number(apiPort) < 1 ||
    Number(apiPort) > 65535
  ) {
    throw new Error("Invalid REIP_LOCAL_API_PORT");
  }
  const backend = "http://127.0.0.1:" + apiPort;
  const proxy = {
    "/healthz": backend,
    "/readyz": backend,
    "/api": backend,
    "/docs": backend,
    "/openapi.json": backend,
  };

  return {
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
  };
});
