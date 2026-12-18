import { defineConfig, devices, PlaywrightTestConfig } from "@playwright/test"
import dotenv from "dotenv"
import path from "path"
import { fileURLToPath } from "url"

/**
 * See https://playwright.dev/docs/test-configuration.
 */

const __dirname = path.dirname(fileURLToPath(import.meta.url))
dotenv.config({ path: path.resolve(__dirname, ".env") })

const PORT = 8888
const BASE_URL = `http://localhost:${PORT}`

// The BAN (address search and reverse geocoding) is replaced by a local stub,
// e2e_tests/ban_stub.mjs: Django is pointed at it through BAN_API_BASE_URL and
// e2e_tests/fixtures.ts routes the browser's own calls to it.
// E2E_LIVE_BAN=1 leaves Django on the real BAN, for the tests that ask for it
// with `test.use({ liveBan: true })`.
const BAN_STUB_PORT = 8887
export const BAN_STUB_URL = `http://localhost:${BAN_STUB_PORT}`
export const LIVE_BAN = !!process.env.E2E_LIVE_BAN
// Locally Django runs in a container: the stub is on its host.
const BAN_STUB_URL_FROM_DJANGO = process.env.CI
  ? BAN_STUB_URL
  : `http://host.docker.internal:${BAN_STUB_PORT}`

// The CI runner has Python and its own Postgres: the server runs directly.
// Locally it runs in the webapp service of docker-compose.yml, against the
// sample database built by `make e2e-prepare`.
const WEB_SERVER_COMMAND = process.env.CI
  ? "uv run python manage.py runserver 0.0.0.0:8888"
  : `docker compose run --rm -p 8888:8888 -e ASSISTANT_V2_STANDALONE_REDIRECT -e WAGTAIL_2FA_REQUIRED ${LIVE_BAN ? "" : "-e BAN_API_BASE_URL "}webapp python manage.py runserver 0.0.0.0:8888`
const LOCAL_SAMPLE_DATABASE_URL =
  "postgres://webapp_sample:webapp_sample@webapp-db:5432/webapp_sample" // pragma: allowlist secret

export const config: PlaywrightTestConfig = {
  testDir: "./e2e_tests",
  timeout: 45000,
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 1,
  workers: 1,
  reporter: process.env.CI ? "blob" : "html",
  webServer: [
    {
      command: "node e2e_tests/ban_stub.mjs",
      port: BAN_STUB_PORT,
      reuseExistingServer: !process.env.CI,
      env: { BAN_STUB_PORT: String(BAN_STUB_PORT) },
      cwd: path.resolve(__dirname),
    },
    {
      command: WEB_SERVER_COMMAND,
      port: PORT,
      reuseExistingServer: !process.env.CI,
      env: {
        ...(process.env as Record<string, string>),
        DATABASE_URL:
          process.env.DB_WEBAPP_SAMPLE ??
          process.env.DATABASE_URL ??
          LOCAL_SAMPLE_DATABASE_URL,
        SECRET_KEY: process.env.SECRET_KEY ?? "local-development-only", // pragma: allowlist secret
        BASE_URL,
        // The debug toolbar is a fixed-position overlay that interferes with
        // layout-sensitive tests (e.g. the autocomplete dropdown clamp at narrow
        // heights). Keep it off for the e2e server regardless of local .env.
        WITH_DJANGO_DEBUG_TOOLBAR: "False",
        // assistant_iframe.spec.ts embeds the assistant from 127.0.0.1, a host
        // distinct from the iframe's.
        ALLOWED_HOSTS: "localhost,127.0.0.1",
        // The tests open the assistant's screens directly, outside any iframe.
        ASSISTANT_V2_STANDALONE_REDIRECT: "False",
        // The admin tests log in with a password only: no second factor.
        WAGTAIL_2FA_REQUIRED: "False",
        ...(LIVE_BAN ? {} : { BAN_API_BASE_URL: BAN_STUB_URL_FROM_DJANGO }),
      },
      cwd: path.resolve(__dirname),
    },
  ],
  use: {
    baseURL: BASE_URL,
    trace: "on-first-retry",
  },
  expect: {
    toHaveScreenshot: {
      pathTemplate: `./__screenshots__/{testFilePath}/{testName}/{arg}{ext}`,
      maxDiffPixelRatio: 0.01,
    },
  },

  /* Configure projects for major browsers */
  projects: [
    {
      name: "chromium",
      grepInvert: /@mobile/,
      use: {
        ...devices["Desktop Chrome"],
        userAgent: "playwright",
        launchOptions: {
          args: [
            "--ignore-certificate-errors",
            "--use-angle=gl",
            "--use-gl=angle",
            "--ignore-gpu-blacklist",
          ],
        },
      },
    },
    {
      name: "Mobile Safari",
      grepInvert: /@desktop/,
      grep: /@mobile|@responsive/,
      use: {
        ...devices["iPhone 12"],
        userAgent: "playwright",
      },
    },
  ],
}

export default defineConfig(config)
