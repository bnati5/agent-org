import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, "../..", "");
  return {
    plugins: [react()],
    server: {
      host: "127.0.0.1",
      port: 3000,
      proxy: {
        "/api": {
          target: "http://127.0.0.1:8000",
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ""),
          configure: (proxy) => {
            proxy.on("proxyReq", (proxyReq, req) => {
              proxyReq.setHeader("X-Agent-Org-Token", env.ORG_CONTROL_GATEWAY_TOKEN || "");
              if (req.url?.match(/^\/api\/v1\/actions\/[^/]+\/approve$/)) {
                proxyReq.setHeader("X-Agent-Org-Human-Token", env.HUMAN_APPROVAL_TOKEN || "");
              }
            });
          },
        },
      },
    },
  };
});
