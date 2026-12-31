import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

function splitPathAndQuery(rawPath: string) {
  const queryIndex = rawPath.indexOf("?");
  if (queryIndex === -1) {
    return { pathname: rawPath, query: "" };
  }
  return { pathname: rawPath.slice(0, queryIndex), query: rawPath.slice(queryIndex) };
}

function isAllowedApiPath(rawPath = "") {
  const { pathname } = splitPathAndQuery(rawPath);
  return (
    pathname === "/api/health" ||
    pathname === "/api/models" ||
    pathname === "/api/models/evaluate" ||
    pathname === "/api/actions" ||
    pathname === "/api/actions/propose" ||
    pathname === "/api/browser/read" ||
    pathname === "/api/browser/workflow" ||
    pathname === "/api/search" ||
    pathname === "/api/daily/assist" ||
    pathname === "/api/maintenance/reports/latest" ||
    pathname === "/api/maintenance/review" ||
    pathname === "/api/opportunities/scan" ||
    pathname === "/api/research/run" ||
    pathname === "/api/research/progress" ||
    pathname === "/api/research/jobs" ||
    pathname === "/api/jobs" ||
    /^\/api\/jobs\/[^/]+$/.test(pathname) ||
    pathname === "/api/tasks/pending" ||
    pathname === "/api/work-items" ||
    /^\/api\/actions\/[^/]+$/.test(pathname) ||
    /^\/api\/actions\/[^/]+\/(approve|reject|execute)$/.test(pathname) ||
    /^\/api\/audit\/[^/]+$/.test(pathname) ||
    pathname === "/api/org/request"
  );
}

function rewriteApiPath(rawPath: string) {
  const { pathname, query } = splitPathAndQuery(rawPath);
  if (pathname === "/api/health") {
    return `/health${query}`;
  }
  if (pathname === "/api/models/evaluate") {
    return `/v1/models/evaluate${query}`;
  }
  if (pathname === "/api/models") {
    return `/v1/models${query}`;
  }
  if (pathname === "/api/actions") {
    return `/v1/actions${query}`;
  }
  if (pathname === "/api/actions/propose") {
    return `/v1/actions/propose${query}`;
  }
  if (pathname === "/api/browser/read") {
    return `/v1/browser/read${query}`;
  }
  if (pathname === "/api/browser/workflow") {
    return `/v1/browser/workflow${query}`;
  }
  if (pathname === "/api/search") {
    return `/v1/search${query}`;
  }
  if (pathname === "/api/daily/assist") {
    return `/v1/daily/assist${query}`;
  }
  if (pathname === "/api/maintenance/reports/latest") {
    return `/v1/maintenance/reports/latest${query}`;
  }
  if (pathname === "/api/maintenance/review") {
    return `/v1/maintenance/review${query}`;
  }
  if (pathname === "/api/opportunities/scan") {
    return `/v1/opportunities/scan${query}`;
  }
  if (pathname === "/api/research/run") {
    return `/v1/research/run${query}`;
  }
  if (pathname === "/api/research/progress") {
    return `/v1/research/progress${query}`;
  }
  if (pathname === "/api/research/jobs") {
    return `/v1/research/jobs${query}`;
  }
  if (pathname === "/api/jobs" || pathname.startsWith("/api/jobs/")) {
    return `${pathname.replace(/^\/api\/jobs/, "/v1/jobs")}${query}`;
  }
  if (pathname === "/api/tasks/pending") {
    return `/v1/tasks/pending${query}`;
  }
  if (pathname === "/api/work-items") {
    return `/v1/work-items${query}`;
  }
  if (pathname.startsWith("/api/actions/")) {
    return `${pathname.replace(/^\/api\/actions/, "/v1/actions")}${query}`;
  }
  if (pathname.startsWith("/api/audit/")) {
    return `${pathname.replace(/^\/api\/audit/, "/v1/audit")}${query}`;
  }
  if (pathname === "/api/org/request") {
    return `/v1/org/request${query}`;
  }
  return "/__blocked__";
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, "../..", "");
  return {
    plugins: [
      react(),
      {
        name: "agent-org-api-allowlist",
        configureServer(server) {
          server.middlewares.use((req, res, next) => {
            const url = req.url || "";
            if ((url === "/api" || url.startsWith("/api/")) && !isAllowedApiPath(url)) {
              res.statusCode = 404;
              res.setHeader("Content-Type", "application/json");
              res.end(JSON.stringify({ detail: "Control Room API path is not allowlisted" }));
              return;
            }
            next();
          });
        },
      },
    ],
    server: {
      host: "127.0.0.1",
      port: 3000,
      proxy: {
        "/api": {
          target: "http://127.0.0.1:8000",
          changeOrigin: true,
          rewrite: rewriteApiPath,
          configure: (proxy) => {
            proxy.on("proxyReq", (proxyReq, req) => {
              proxyReq.setHeader("X-Agent-Org-Token", env.ORG_CONTROL_GATEWAY_TOKEN || "");
              if (req.url === "/api/org/request") {
                proxyReq.setHeader("X-Agent-Org-Surface", "control_room");
              }
              if (/^\/(?:api|v1)\/actions\/[^/]+\/(approve|reject)$/.test(splitPathAndQuery(req.url || "").pathname)) {
                proxyReq.setHeader("X-Agent-Org-Human-Token", env.HUMAN_APPROVAL_TOKEN || "");
              }
            });
          },
        },
      },
    },
  };
});
