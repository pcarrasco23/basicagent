import { defineConfig } from "vite";

// Proxy API + WebSocket calls to FastAPI so the browser sees one origin (no CORS needed).
export default defineConfig({
  server: {
    proxy: {
      "/jobs": "http://localhost:8000",
      "/documents": "http://localhost:8000",
      "/ws": { target: "ws://localhost:8000", ws: true },
    },
  },
});
