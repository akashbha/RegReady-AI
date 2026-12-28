import path from "path";
import { fileURLToPath } from "url";
import { defineConfig, devices } from "@playwright/test";

const currentDir = path.dirname(fileURLToPath(import.meta.url));
const backendPython =
  process.platform === "win32"
    ? path.resolve(currentDir, "../backend/.venv/Scripts/python.exe")
    : path.resolve(currentDir, "../backend/.venv/bin/python");

export const E2E_DEV_JWT_SECRET =
  process.env.DEV_AUTH_JWT_SECRET || "playwright-e2e-test-signing-key-32bytes";

export default defineConfig({
  testDir: "./tests",
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:5173",
    trace: "on-first-retry",
  },
  projects: [
    {
      name: "desktop-chromium",
      use: { ...devices["Desktop Chrome"] },
    },
    {
      name: "mobile-chromium",
      use: { ...devices["Pixel 7"] },
    },
  ],
  webServer: [
    {
      command: `"${backendPython}" -m uvicorn app.main:app --host 127.0.0.1 --port 8000`,
      url: "http://127.0.0.1:8000/api/v1/health",
      cwd: path.resolve(currentDir, "../backend"),
      env: {
        ...process.env,
        APP_ENV: "test",
        DEV_REPOSITORY_MODE: "memory",
        DEV_AUTH_JWT_SECRET: E2E_DEV_JWT_SECRET,
        SYNTHETIC_FIXTURES_ENABLED: "true",
        ORGANIZER_JOURNEY_CONFIRMED: "false",
        SUPABASE_URL: "",
        SUPABASE_PUBLISHABLE_KEY: "",
        SUPABASE_SECRET_KEY: "",
        SUPABASE_ANON_KEY: "",
        SUPABASE_SERVICE_ROLE_KEY: "",
        SUPABASE_JWT_SECRET: "",
        SUPABASE_JWKS_URL: "",
        DATABASE_URL: "",
        APP_DATABASE_URL: "",
        SARVAM_API_KEY: "",
        LLM_PROVIDER: "unconfigured",
        LLM_MODEL: "",
        LLM_API_KEY: "",
      },
      reuseExistingServer: false,
      timeout: 30000,
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 5173",
      env: { ...process.env, VITE_ENABLE_TEST_ACCESS: "true", VITE_SUPABASE_URL: "", VITE_SUPABASE_PUBLISHABLE_KEY: "", VITE_ENABLE_GOOGLE_AUTH: "false" },
      url: "http://127.0.0.1:5173",
      reuseExistingServer: !process.env.CI,
      timeout: 30000,
    },
  ],
});
