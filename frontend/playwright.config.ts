import { defineConfig } from "@playwright/test";

/** Browser tests against a running API and its database: E2E_URL (the web page) and E2E_DATABASE_URL (a throwaway database). */
export default defineConfig({
  testDir: "e2e", timeout: 60_000, workers: 1, retries: 0, forbidOnly: !!process.env.CI,
  expect: { timeout: 10_000 },
  use: { baseURL: process.env.E2E_URL ?? "http://localhost:4173", viewport: { width: 1440, height: 900 }, screenshot: "only-on-failure", trace: "retain-on-failure" },
});
