import path from "node:path";
import { defineConfig } from "@playwright/test";

// The tests start their own API (fresh data folder, own SQLite file) and web app on spare ports, so they
// never touch a running dev setup or its data.
const API_PORT = 8010;
const WEB_PORT = 3010;
const DATA = path.join(__dirname, "e2e", ".data");
const API_DIR = path.join(__dirname, "..", "api");

export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    viewport: { width: 1440, height: 900 },
    // traces only in CI, kept for failed tests (uploaded as an artifact by the workflow)
    trace: process.env.CI ? "retain-on-failure" : "off",
  },
  webServer: [
    {
      command: `rm -rf "${DATA}" && mkdir -p "${DATA}" && cd "${API_DIR}" && python3 -m uvicorn app.main:app --port ${API_PORT}`,
      url: `http://127.0.0.1:${API_PORT}/api/health`,
      env: { BOQ_DATA_DIR: DATA, DATABASE_URL: `sqlite:///${DATA}/e2e.db`, ANTHROPIC_API_KEY: "" },
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      // a production build: the dev server's on-demand compiling is flaky under test (Next.js invariant errors)
      command: `npx next build && npx next start -p ${WEB_PORT}`,
      url: `http://127.0.0.1:${WEB_PORT}`,
      env: { BOQ_API_URL: `http://127.0.0.1:${API_PORT}`, NEXT_DIST_DIR: ".next-e2e" },
      reuseExistingServer: false,
      timeout: 300_000,
    },
  ],
});
