import { expect } from "@playwright/test"
import { test } from "./fixtures"
import {
  mockApiAdresse,
  navigateTo,
  searchCarteAndWaitForActeurs,
  switchToListeMode,
} from "./helpers"

test.describe("♿ RGAA 5.4 — Titre du tableau du mode liste", () => {
  test("Le tableau a un titre pertinent, sans changer son rendu visuel", async ({
    page,
  }) => {
    await mockApiAdresse(page)
    await navigateTo(page, "/carte")
    await searchCarteAndWaitForActeurs(page, "auray")
    await switchToListeMode(page)

    const liste = page.getByTestId("liste-mode-container")
    const table = liste.getByRole("table", {
      name: "Liste des lieux et solutions correspondant à votre recherche",
    })
    await expect(table).toBeVisible()
    await expect(table.locator("caption")).toHaveCount(1)

    const captionBox = await table.locator("caption").boundingBox()
    expect(captionBox?.height ?? 0).toBeLessThanOrEqual(1)
  })
})
