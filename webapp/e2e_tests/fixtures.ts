import { test as base, expect } from "@playwright/test"
import { BAN_STUB_URL, LIVE_BAN } from "../playwright.config"

// The browser's own calls to the BAN: the formulaire's legacy autocomplete and
// the admin map search. Django's calls go through BAN_API_BASE_URL.
const BAN_URL = /^https:\/\/data\.geopf\.fr\/geocodage\//

interface Options {
  /**
   * `test.use({ liveBan: true })` lets a test reach the real BAN. It then
   * only runs with E2E_LIVE_BAN=1, which also leaves Django on the real BAN.
   */
  liveBan: boolean
}

export const test = base.extend<Options & { banStub: void; forEachTest: void }>({
  liveBan: [false, { option: true }],
  banStub: [
    async ({ context, liveBan }, use, testInfo) => {
      testInfo.skip(liveBan && !LIVE_BAN, "Needs the real BAN: run with E2E_LIVE_BAN=1")
      if (!liveBan) {
        await context.route(BAN_URL, async (route) => {
          const { pathname, search } = new URL(route.request().url())
          const endpoint = pathname.replace("/geocodage", "")
          const response = await context.request.get(BAN_STUB_URL + endpoint + search)
          await route.fulfill({ response })
        })
      }
      await use()
    },
    { auto: true },
  ],
  forEachTest: [
    async ({ page }, use, testInfo) => {
      await use()
      const hasRegressionTag = testInfo.tags.includes("@regression")
      if (hasRegressionTag) {
        await expect.soft(page).toHaveScreenshot({
          fullPage: true,
          timeout: 15000,
        })
      }
    },
    { auto: true },
  ],
})
