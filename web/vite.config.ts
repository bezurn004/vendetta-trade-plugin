/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// During development (npm run dev), API calls go to the api container on
// port 8000. The paths below are the API's own; the app uses hash URLs, so
// none of its pages clash with them.
const api = process.env.EVO_API ?? "http://127.0.0.1:8000";
const apiPaths = [
  "/health",
  "/stations",
  "/prices",
  "/items",
  "/routes",
  "/producer-map",
  "/shortages",
  "/stockpile",
  "/ledger",
  "/state",
  "/openapi.json",
  "/docs",
];

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    proxy: {
      ...Object.fromEntries(apiPaths.map((p) => [p, api])),
      "/live": { target: api.replace(/^http/, "ws"), ws: true },
    },
  },
  build: { outDir: "dist", sourcemap: true, chunkSizeWarningLimit: 1500 },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
