import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// `npm run dev` serves the UI on :5173 and proxies API calls to the FastAPI server on :8000.
// `npm run build` writes the production bundle where FastAPI serves it (prag/static/dist).
// changeOrigin stays off: the server refuses writes whose Origin and Host differ.
const api = "http://127.0.0.1:8000";
const proxied = ["/query", "/chat", "/conversations", "/messages", "/access", "/health", "/me", "/auth", "/users", "/audit", "/analytics", "/workspace", "/exposure", "/shared", "/documents", "/demo"];

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { outDir: "../prag/static/dist", emptyOutDir: true },
  server: { proxy: Object.fromEntries(proxied.map((p) => [p, { target: api, changeOrigin: false }])) },
});
