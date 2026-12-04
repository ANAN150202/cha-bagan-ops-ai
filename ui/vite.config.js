import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dashboard calls /api/...; Vite forwards it to the Python API on port 8000.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
