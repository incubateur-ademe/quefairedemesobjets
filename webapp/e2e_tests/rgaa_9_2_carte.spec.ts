import { test, expect, FrameLocator, Page } from "@playwright/test"
import {
  getIframe,
  mockApiAdresse,
  navigateTo,
  searchCarteAndWaitForActeurs,
  switchToListeMode,
  TIMEOUT,
} from "./helpers"

async function expectCarteStructure(context: Page | FrameLocator) {
  const mains = context.getByRole("main")
  await expect(mains).toHaveCount(1)
  await expect(context.locator("main#content")).toBeAttached()

  const banner = context.locator('header[role="banner"]')
  await expect(banner).toHaveCount(1)
  await expect(mains.locator('header[role="banner"]')).toHaveCount(0)
  await expect(banner.locator("xpath=following::main[@id='content']")).toHaveCount(1)

  const nav = banner.getByRole("navigation", { name: "Mode d'affichage" })
  await expect(nav).toHaveCount(1)
  await expect(banner.locator('nav[data-testid="view-mode-nav"]')).toHaveCount(1)
}

test.describe("♿ RGAA 9.2 — Structure du document de la carte", () => {
  test("La carte en page directe a un header avant le main et un nav", async ({
    page,
  }) => {
    await navigateTo(page, "/carte")
    await expectCarteStructure(page)
  })

  test("La carte en iframe a un header avant le main et un nav", async ({ page }) => {
    await navigateTo(page, "/robots.txt")
    await page.evaluate(() => {
      const frame = document.createElement("iframe")
      frame.id = "carte"
      frame.src = "/carte"
      document.body.appendChild(frame)
    })
    const iframe = getIframe(page, "carte")
    await expect(iframe.locator("body")).toBeAttached({ timeout: TIMEOUT.DEFAULT })
    await expectCarteStructure(iframe)
  })

  test("/carte?in_page=1 ouvert directement garde son main", async ({ page }) => {
    await navigateTo(page, "/carte?in_page=1")
    await expectCarteStructure(page)
  })

  test("La carte intégrée à une fiche n'a qu'un main après recherche, mode liste et pagination", async ({
    page,
  }) => {
    test.slow()
    await mockApiAdresse(page)
    const carteRequests: { url: string; turboFrame: string | undefined }[] = []
    page.on("request", (request) => {
      if (new URL(request.url()).pathname.startsWith("/carte")) {
        carteRequests.push({
          url: request.url(),
          turboFrame: request.headers()["turbo-frame"],
        })
      }
    })

    await navigateTo(page, "/categories/chaussures/")
    const carte = page.locator('turbo-frame[data-testid="carte"]')
    await expect(carte).toHaveAttribute("complete", "", { timeout: TIMEOUT.DEFAULT })
    await searchCarteAndWaitForActeurs(page, "auray", page, { parentLocator: carte })
    await expect(page.getByRole("main")).toHaveCount(1)

    await switchToListeMode(carte)
    await expect(page.getByRole("main")).toHaveCount(1)

    const pagination = carte.getByRole("navigation", { name: "Pagination" })
    await pagination.getByRole("button", { name: /suivante|next page/i }).click()
    await expect(pagination.locator('[aria-current="page"]')).toContainText("2")
    await expect(page.getByRole("main")).toHaveCount(1)
    await expect(page.locator("main#content")).toHaveCount(1)

    expect(carteRequests.length).toBeGreaterThan(3)
    for (const { url, turboFrame } of carteRequests) {
      expect(turboFrame, url).toBeTruthy()
      expect(new URL(url).searchParams.get("in_page"), url).toBe("1")
    }
  })

  for (const path of [
    "/",
    "/categories/chaussures/",
    "/dechet/dechets-alimentaires",
    "/carte",
    "/formulaire",
  ]) {
    test(`${path} a un seul main et aucun id dupliqué`, async ({ page }) => {
      await navigateTo(page, path)
      for (const carteFrame of await page
        .locator('turbo-frame[data-testid="carte"]')
        .all()) {
        await expect(carteFrame).toHaveAttribute("complete", "", {
          timeout: TIMEOUT.DEFAULT,
        })
      }

      const duplicatedIds = await page.evaluate(() => {
        const counts = new Map<string, number>()
        for (const element of document.querySelectorAll("[id]")) {
          counts.set(element.id, (counts.get(element.id) ?? 0) + 1)
        }
        return [...counts].filter(([, count]) => count > 1).map(([id]) => id)
      })
      expect(duplicatedIds).toEqual([])

      await expect(page.getByRole("main")).toHaveCount(1)
      await expect(page.locator('main [role="banner"]')).toHaveCount(0)
    })
  }
})
