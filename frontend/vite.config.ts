import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  // The static build is served from a sub-path on GitHub Pages, so its asset URLs are relative.
  base: process.env.VITE_STATIC_DATA === "1" ? "./" : "/",
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
