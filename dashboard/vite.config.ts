import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
// Dev: proxy to the control service so the browser needs no CORS.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000", "/ws": { target: "ws://127.0.0.1:8000", ws: true } } },
});
