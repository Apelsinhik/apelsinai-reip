import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode, command, isPreview }) => {
  const local = loadEnv(mode, ".", "REIP_LOCAL_");
  const apiPort = local.REIP_LOCAL_API_PORT ?? "8000";
  const native =
    mode === "native" ||
    (command === "serve" &&
      !isPreview &&
      mode === "development" &&
      local.REIP_LOCAL_FRONTEND_MODE === "native");
  const profile = new URL(
    native ? "./native/entry.tsx" : "./src/edition.tsx",
    import.meta.url,
  );
  const entry = decodeURIComponent(profile.pathname).replace(
    /^\/(?=[a-z]:)/i,
    "",
  );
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
    resolve: {
      alias: { "@reip/edition": entry },
      dedupe: ["react", "react-dom"],
    },
    publicDir: false,
    build: {
      outDir: native ? "private/native-brand/dist" : "dist",
      sourcemap: false,
      ...(native ? { assetsInlineLimit: 0 } : {}),
    },
    server: {
      host: "127.0.0.1",
      port: 5173,
      strictPort: true,
      proxy,
      fs: {
        deny: [
          ".env",
          ".env.*",
          "*.{crt,pem}",
          "**/.git/**",
          "**/APELSINAI-Product-Starter-Kit/**",
          ...(native ? ["**/private/compatibility/**"] : ["**/private/**"]),
        ],
      },
    },
    preview: {
      host: "127.0.0.1",
      port: 5173,
      strictPort: true,
      proxy,
    },
  };
});
