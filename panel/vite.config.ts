import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `npm run dev` serves the page with hot reload and forwards /api to `adtech panel`.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // changeOrigin: the panel only answers requests addressed to 127.0.0.1
      "/api": { target: "http://127.0.0.1:8780", changeOrigin: true },
    },
  },
});
