import { defineConfig, devices } from "@playwright/test";

const API_PORT = 18080;
const UNUSED_PORT = 18081;
export const WEB_URL = "http://localhost:13000";
export const WEB_WITHOUT_API_URL = "http://localhost:13001";

export default defineConfig({
  testDir: "e2e",
  forbidOnly: Boolean(process.env.CI),
  use: { ...devices["Desktop Chrome"], trace: "retain-on-failure" },
  webServer: [
    {
      command: "go run ./cmd/api",
      cwd: "../../services/api",
      env: { PORT: String(API_PORT), SAMPLES_DIR: "../../data/samples" },
      url: `http://localhost:${API_PORT}/healthz`,
    },
    {
      command: "pnpm start --port 13000",
      env: { API_URL: `http://localhost:${API_PORT}` },
      url: WEB_URL,
    },
    {
      command: "pnpm start --port 13001",
      env: { API_URL: `http://localhost:${UNUSED_PORT}` },
      port: 13001,
    },
  ],
});
