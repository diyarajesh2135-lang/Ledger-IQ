import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import path from "node:path";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "client", "src") } },
  envDir: path.resolve(import.meta.dirname),
  root: path.resolve(import.meta.dirname, "client"),
  build: {
    outDir: path.resolve(import.meta.dirname, "dist/public"),
    emptyOutDir: true,
    rollupOptions: { output: { manualChunks: { react: ["react", "react-dom", "wouter"] } } },
  },
  server: {
    port: 3000,
    host: true,
    // LEDGERIQ_API_PROXY lets the end-to-end tests point at their own, isolated backend.
    proxy: { "/api/v1": { target: process.env.LEDGERIQ_API_PROXY ?? "http://127.0.0.1:8000", changeOrigin: true } },
  },
});
