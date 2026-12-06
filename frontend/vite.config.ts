import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The static build (GitHub Pages) is served from a sub-path, so its asset URLs are relative.
// It goes to its own directory: `pgd serve` serves dist/ and must keep talking to the API.
const isStatic = process.env.VITE_STATIC_DATA === "1";

export default defineConfig({
  plugins: [react()],
  base: isStatic ? "./" : "/",
  build: { outDir: isStatic ? "dist-static" : "dist" },
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
