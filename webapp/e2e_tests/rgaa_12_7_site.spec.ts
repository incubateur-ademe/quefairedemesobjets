import { expect } from "@playwright/test"
import { test } from "./fixtures"
import { getIframe, navigateTo } from "./helpers"

test.use({ locale: "fr-FR" })

const PAGES = [
  "/",
  "/categories/chaussures/",
  "/carte",
  "/formulaire",
  "/plan-du-site/",
]

test.describe("♿ RGAA 12.7 — Liens d'évitement", () => {
  for (const path of PAGES) {
    test(`Chaque lien d'évitement de ${path} mène à sa cible`, async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 900 })
      await navigateTo(page, path)

      const links = page.locator(".fr-skiplinks a")
      const hrefs = await links.evaluateAll((anchors) =>
        anchors.map((anchor) => anchor.getAttribute("href") ?? ""),
      )
      expect(hrefs.length).toBeGreaterThan(0)

      for (const href of hrefs) {
        expect(href).toMatch(/^#.+/)
        const target = page.locator(`[id="${href.slice(1)}"]`)
        await expect(target, `cible de ${href}`).toHaveCount(1)

        await page.locator(`.fr-skiplinks a[href="${href}"]`).focus()
        await page.keyboard.press("Enter")
        const focusIsOnTarget = await target.evaluate(
          (element) =>
            element === document.activeElement ||
            element.contains(document.activeElement),
        )
        expect(focusIsOnTarget, `le focus suit ${href}`).toBe(true)
      }
    })
  }

  test("Dans une iframe, le lien « Contenu » ne recharge pas la carte", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await navigateTo(page, "/lookbook/preview/iframe/carte")
    const iframe = getIframe(page, "carte")
    await expect(iframe.locator("#logo a")).toHaveAttribute("href", /utm_source=qfdmod/)
    const skipLink = iframe.locator('.fr-skiplinks a[href$="#content"]')
    await expect(skipLink).toHaveAttribute("href", "#content")

    await iframe.locator("body").evaluate(() => {
      ;(window as unknown as { notReloaded: boolean }).notReloaded = true
    })
    await skipLink.focus()
    await page.keyboard.press("Enter")

    await expect(iframe.locator("main#content")).toBeFocused()
    expect(
      await iframe
        .locator("body")
        .evaluate(() => (window as unknown as { notReloaded?: boolean }).notReloaded),
    ).toBe(true)
  })
})
