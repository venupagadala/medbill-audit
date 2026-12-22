import { defineConfig, devices } from "@playwright/test";

// Uses seven ports in a row. Set E2E_PORT to run several checkouts at once.
const WEB_PORT = Number(process.env.E2E_PORT ?? 13000);
const WEB_WITHOUT_API_PORT = WEB_PORT + 1;
const API_PORT = WEB_PORT + 2;
const UNUSED_PORT = WEB_PORT + 3;
const WEB_WITH_WAKING_API_PORT = WEB_PORT + 4;
const WAKING_API_PORT = WEB_PORT + 5;
const API_WITH_SAVED_RESULTS_PORT = WEB_PORT + 6;
// The database is the one from `make migrate`. The value is local only.
export const DATABASE_URL =
  process.env.DATABASE_URL ??
  "postgres://postgres:postgres@localhost:54329/medbill?sslmode=disable";
export const WEB_URL = `http://localhost:${WEB_PORT}`;
export const WEB_WITHOUT_API_URL = `http://localhost:${WEB_WITHOUT_API_PORT}`;
export const WEB_WITH_WAKING_API_URL = `http://localhost:${WEB_WITH_WAKING_API_PORT}`;
/** The API as it is deployed. The other one has samples without results, so that a case waits. */
export const API_WITH_SAVED_RESULTS_URL = `http://localhost:${API_WITH_SAVED_RESULTS_PORT}`;
// Local values only.
const API_ENV = {
  DATABASE_URL,
  WEB_ORIGIN: WEB_URL,
  AI_URL: `http://localhost:${UNUSED_PORT}`,
  AI_WAKE_SECRET: "local-wake-secret-not-for-production",
  SWEEP_SECRET: "local-sweep-secret-not-for-production",
};

export default defineConfig({
  testDir: "e2e",
  forbidOnly: Boolean(process.env.CI),
  use: { ...devices["Desktop Chrome"], trace: "retain-on-failure" },
  webServer: [
    {
      command:
        'rm -rf "$SAMPLES_DIR" && cp -R ../../data/samples "$SAMPLES_DIR" && ' +
        'rm "$SAMPLES_DIR"/*/results.json && go run ./cmd/api',
      cwd: "../../services/api",
      env: {
        ...API_ENV,
        PORT: String(API_PORT),
        SAMPLES_DIR: "../../apps/web/.samples-without-results",
      },
      url: `http://localhost:${API_PORT}/healthz`,
    },
    {
      command: "go run ./cmd/api",
      cwd: "../../services/api",
      env: {
        ...API_ENV,
        PORT: String(API_WITH_SAVED_RESULTS_PORT),
        SAMPLES_DIR: "../../data/samples",
      },
      url: `${API_WITH_SAVED_RESULTS_URL}/healthz`,
    },
    {
      command: `pnpm start --port ${WEB_PORT}`,
      env: { API_URL: `http://localhost:${API_PORT}` },
      url: WEB_URL,
    },
    {
      command: `pnpm start --port ${WEB_WITHOUT_API_PORT}`,
      env: { API_URL: `http://localhost:${UNUSED_PORT}` },
      port: WEB_WITHOUT_API_PORT,
    },
    {
      command: "node e2e/waking-api.mjs",
      env: { PORT: String(WAKING_API_PORT) },
      port: WAKING_API_PORT,
    },
    {
      command: `pnpm start --port ${WEB_WITH_WAKING_API_PORT}`,
      env: { API_URL: `http://localhost:${WAKING_API_PORT}` },
      port: WEB_WITH_WAKING_API_PORT,
    },
  ],
});
