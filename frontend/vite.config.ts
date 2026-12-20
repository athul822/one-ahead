import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backendTarget = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../app/static",
    emptyOutDir: true,
  },
  server: {
    proxy: {
      "/health": backendTarget,
      "/auth": backendTarget,
      "/posts": backendTarget,
      "/unarchive": backendTarget,
      "/archive": backendTarget,
      "/folders": backendTarget,
      "/settings": backendTarget,
      "/session": backendTarget,
      "/media-thumb": backendTarget,
    },
  },
});
