import { defineConfig } from "@playwright/test";

// Smoke test against a running api container (or evo-api) that has the
// sample data loaded and serves the built app. See .github/workflows/ci.yml.
export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  retries: 0,
  workers: 1,
  use: {
    baseURL: process.env.EVO_URL ?? "http://127.0.0.1:8000",
    viewport: { width: 600, height: 900 },
    trace: "off",
  },
});
