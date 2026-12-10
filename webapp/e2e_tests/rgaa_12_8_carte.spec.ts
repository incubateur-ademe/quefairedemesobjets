import { expect } from "@playwright/test"
import { test } from "./fixtures"
import {
  mockApiAdresse,
  navigateTo,
  searchCarteAndWaitForActeurs,
  TIMEOUT,
} from "./helpers"

const MARKER = '.maplibregl-marker[data-controller="pinpoint"]:not(.home-icon)'

async function openFicheFromMarker(page: import("@playwright/test").Page) {
  await mockApiAdresse(page)
  await navigateTo(page, "/carte")
  await searchCarteAndWaitForActeurs(page, "auray")
  const marker = page.locator(MARKER).first()
  await marker.focus()
  await page.keyboard.press("Enter")
  const fiche = page.locator("#acteurDetailsPanel")
  await expect(fiche.getByTestId("acteur-title")).toBeVisible({
    timeout: TIMEOUT.DEFAULT,
  })
  return { fiche, marker }
}

test.describe("♿ RGAA 12.8 — Ordre de tabulation du partage et de la fiche", () => {
  test("Les liens de partage ne sont pas une barre d'outils", async ({ page }) => {
    const { fiche } = await openFicheFromMarker(page)
    await expect(fiche.locator("[role='toolbar']")).toHaveCount(0)
    await expect(fiche.locator(".fr-share")).toHaveCount(1)
  })

  test("Sur mobile, la fiche ouverte depuis un repère garde le focus et le rend au repère", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    const { fiche, marker } = await openFicheFromMarker(page)

    expect(await fiche.evaluate((el) => el.matches(":modal"))).toBe(true)

    const tabbableCount = await fiche.evaluate(
      (el) =>
        [
          ...el.querySelectorAll<HTMLElement>(
            'a[href], button:not([disabled]), input:not([disabled]), select, textarea, summary, [tabindex]:not([tabindex="-1"])',
          ),
        ].filter((node) => node.checkVisibility({ checkVisibilityCSS: true })).length,
    )
    for (let i = 0; i < tabbableCount + 3; i++) {
      await page.keyboard.press("Tab")
      expect(await fiche.evaluate((el) => el.contains(document.activeElement))).toBe(
        true,
      )
    }

    await page.keyboard.press("Escape")
    await expect(fiche).toBeHidden()
    await expect(marker).toBeFocused()
  })

  test("Fiche ouverte à 1280 px puis fenêtre réduite à 390 px : le focus reste dans la fiche", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 844 })
    const { fiche, marker } = await openFicheFromMarker(page)
    expect(await fiche.evaluate((el) => el.matches(":modal"))).toBe(false)
    await expect(marker).toHaveClass(/active-pinpoint/)

    await page.setViewportSize({ width: 390, height: 844 })
    await expect.poll(() => fiche.evaluate((el) => el.matches(":modal"))).toBe(true)
    await expect(fiche).toBeVisible()
    await expect(fiche.getByTestId("acteur-title")).toBeVisible()
    expect(await fiche.evaluate((el) => el.contains(document.activeElement))).toBe(true)

    for (let i = 0; i < 40; i++) {
      await page.keyboard.press("Tab")
      expect(await fiche.evaluate((el) => el.contains(document.activeElement))).toBe(
        true,
      )
    }

    await expect(marker).toHaveClass(/active-pinpoint/)
    await page.keyboard.press("Escape")
    await expect(fiche).toBeHidden()
    await expect(marker).toBeFocused()
    await expect(marker).not.toHaveClass(/active-pinpoint/)
  })

  test("Fiche ouverte à 390 px puis fenêtre élargie à 1280 px : la carte redevient utilisable", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    const { fiche } = await openFicheFromMarker(page)
    expect(await fiche.evaluate((el) => el.matches(":modal"))).toBe(true)

    await page.setViewportSize({ width: 1280, height: 844 })
    await expect.poll(() => fiche.evaluate((el) => el.matches(":modal"))).toBe(false)
    await expect(fiche).toBeVisible()
    await expect(fiche.getByTestId("acteur-title")).toBeVisible()
    expect(await fiche.evaluate((el) => el.contains(document.activeElement))).toBe(true)

    const panelLeft = (await fiche.boundingBox())?.x ?? 0
    const markers = page.locator(MARKER)
    const reachable = await markers.evaluateAll(
      (nodes, left) =>
        nodes.findIndex((node) => {
          const box = node.getBoundingClientRect()
          const hit = document.elementFromPoint(
            box.left + box.width / 2,
            box.top + box.height / 2,
          )
          return (
            box.right < left - 10 && box.left > 0 && box.top > 0 && node.contains(hit)
          )
        }),
      panelLeft,
    )
    expect(reachable).toBeGreaterThanOrEqual(0)
    await markers.nth(reachable).click({ timeout: TIMEOUT.DEFAULT })
  })
})
