import { expect, Locator } from "@playwright/test"
import { test } from "./fixtures"
import {
  clickFirstClickableActeurMarker,
  mockApiAdresse,
  navigateTo,
  searchCarteAndWaitForActeurs,
  switchToListeMode,
} from "./helpers"

const SECTION_TITLES = ["Adresse", "Services disponibles"]

async function headingPlan(root: Locator) {
  return root.evaluate((el) =>
    [...el.querySelectorAll("h1, h2, h3, h4, h5, h6")].map((heading) => ({
      level: Number(heading.tagName[1]),
      text: (heading.textContent ?? "").trim(),
    })),
  )
}

function expectHierarchy(plan: { level: number; text: string }[], titleLevel: number) {
  expect(plan[0].level).toBe(titleLevel)
  let previous = titleLevel
  for (const { level, text } of plan.slice(1)) {
    expect(level, text).toBeGreaterThan(titleLevel)
    expect(level - previous, text).toBeLessThanOrEqual(1)
    previous = level
  }
  for (const title of SECTION_TITLES) {
    const section = plan.find(({ text }) => text === title)
    expect(section?.level, title).toBe(titleLevel + 1)
  }
}

test.describe("♿ RGAA 9.1 — Niveaux de titres de la fiche d'un lieu", () => {
  test("La fiche ouverte depuis un repère, la fiche modale du mode liste et la page autonome ont une hiérarchie de titres cohérente", async ({
    page,
  }) => {
    await mockApiAdresse(page)
    await navigateTo(page, "/carte")
    await searchCarteAndWaitForActeurs(page, "auray")

    await clickFirstClickableActeurMarker(page)
    const fiche = page.locator("#acteurDetailsPanel")
    await expect(fiche.getByTestId("acteur-title")).toBeVisible()
    expectHierarchy(await headingPlan(fiche), 3)
    await page.keyboard.press("Escape")

    await switchToListeMode(page)
    await page.getByTestId("voir-la-fiche").first().click()
    await expect(fiche.getByTestId("acteur-title")).toBeVisible()
    expectHierarchy(await headingPlan(fiche), 3)

    const url = await page
      .getByTestId("voir-la-fiche")
      .first()
      .getAttribute("data-frame-link-url-value")
    const standalone = new URL(url ?? "", page.url()).pathname
    await navigateTo(page, standalone)
    expectHierarchy(await headingPlan(page.locator("article[data-acteur-uuid]")), 1)
  })
})
