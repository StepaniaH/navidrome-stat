import { defineConfig, devices } from "@playwright/test";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const databasePath = path.join(
  os.tmpdir(),
  `navidrome-stat-e2e-${process.pid}.sqlite`,
);
const realDatabasePath = path.join(os.tmpdir(), `navidrome-stat-e2e-real-${process.pid}.sqlite`);
const serverEnvironment = {
  ...process.env,
  PYTHON_DOTENV_DISABLED: "1",
  NAVIDROME_URL: "",
  NAVIDROME_USER: "",
  NAVIDROME_PASS: "",
  STATS_API_TOKEN: "",
  STATS_READ_ONLY_TOKEN: "",
  STATS_READ_ONLY_SOURCE_ID: "",
  STATS_READ_ONLY_USERNAME: "",
  LISTENBRAINZ_INGEST_TOKEN: "",
  LISTENBRAINZ_INGEST_USERNAME: "",
  STATS_SUPPORTER_KEY: "",
  STATS_SUPPORTER_SHOW_HEADER: "",
};

export default defineConfig({
  testDir: "./tests/e2e",
  globalTeardown: path.join(__dirname, "tests/e2e/global-teardown.js"),
  metadata: { e2eDatabasePaths: [databasePath, realDatabasePath] },
  timeout: 30_000,
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: "http://127.0.0.1:39422",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: [{
    command: `${process.env.CI ? "python3" : ".venv/bin/python"} -m uvicorn src.main:app --host 127.0.0.1 --port 39422`,
    url: "http://127.0.0.1:39422/health",
    reuseExistingServer: false,
    timeout: 30_000,
    env: { ...serverEnvironment, DATABASE_URL: databasePath },
  }, {
    command: `${process.env.CI ? "python3" : ".venv/bin/python"} tests/e2e/real_server.py`,
    url: "http://127.0.0.1:39424/health",
    reuseExistingServer: false,
    timeout: 30_000,
    env: { ...serverEnvironment, DATABASE_URL: realDatabasePath },
  }],
});
