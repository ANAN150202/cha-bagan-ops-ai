import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dashboard calls /api/...; Vite forwards it to the Python API (port 8000 unless
// API_URL says otherwise, e.g. API_URL=http://localhost:8001).
const apiUrl = process.env.API_URL || "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: Number(process.env.UI_PORT) || 5173,
    proxy: {
      "/api": {
        target: apiUrl,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
