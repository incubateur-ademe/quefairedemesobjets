import { expect } from "@playwright/test"
import { test } from "./fixtures"
import {
  mockApiAdresse,
  navigateTo,
  searchCarteAndWaitForActeurs,
  switchToListeMode,
} from "./helpers"

test.describe("♿ RGAA 1.2 — Images de décoration de la fiche d'un lieu", () => {
  test("Les images et icônes de la fiche sont ignorées des technologies d'assistance", async ({
    page,
  }) => {
    await mockApiAdresse(page)
    await navigateTo(page, "/carte")
    await searchCarteAndWaitForActeurs(page, "auray")
    await switchToListeMode(page)

    const urls = await page
      .getByTestId("voir-la-fiche")
      .evaluateAll((buttons) =>
        buttons.map((button) => button.getAttribute("data-frame-link-url-value") ?? ""),
      )
    expect(urls.length).toBeGreaterThan(0)

    const offenders = await page.evaluate(async (fichesUrls) => {
      const found: string[] = []
      let images = 0
      for (const url of fichesUrls) {
        const html = await (await fetch(url)).text()
        const doc = new DOMParser().parseFromString(html, "text/html")
        for (const img of doc.querySelectorAll("img")) {
          images += 1
          if (img.getAttribute("alt") !== "") found.push(`img alt="${img.alt}"`)
        }
        for (const svg of doc.querySelectorAll("svg")) {
          const isHidden = svg.closest("[aria-hidden='true']") !== null
          const isNamed = svg.hasAttribute("aria-label") || svg.hasAttribute("role")
          if (!isHidden && !isNamed) found.push(`svg ${svg.outerHTML.slice(0, 60)}`)
        }
      }
      return { found: [...new Set(found)], images }
    }, urls)

    expect(offenders.images, "des images dans les fiches").toBeGreaterThan(0)
    expect(offenders.found).toEqual([])
  })
})
