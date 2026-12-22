import { defineConfig } from "vite";

// Node global, declared here because @types/node isn't installed.
declare const process: { env: Record<string, string | undefined> };

// Where the FastAPI server is: localhost when run directly, http://api:8000 in docker-compose.
const api = process.env.API_URL ?? "http://localhost:8000";

// Proxy API + WebSocket calls to FastAPI so the browser sees one origin (no CORS needed).
export default defineConfig({
  server: {
    proxy: {
      "/jobs": api,
      "/documents": api,
      "/ws": { target: api, ws: true },
    },
  },
});
