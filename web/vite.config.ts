import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";

const webSrcPath = decodeURIComponent(new URL("./src/web", import.meta.url).pathname).replace(
  /^\/([A-Za-z]:\/)/,
  "$1",
);

export default defineConfig({
  plugins: [react(), tailwind()],
  resolve: {
    alias: {
      "@": webSrcPath,
    },
  },
  server: {
    port: 5173,
    allowedHosts: true,
    proxy: {
      "/api/voice": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        ws: true,
      },
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
