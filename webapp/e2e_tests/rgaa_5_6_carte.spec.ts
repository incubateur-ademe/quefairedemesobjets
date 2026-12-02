import { expect } from "@playwright/test"
import { test } from "./fixtures"
import {
  mockApiAdresse,
  navigateTo,
  searchCarteAndWaitForActeurs,
  switchToListeMode,
} from "./helpers"

test.describe("♿ RGAA 5.6 — En-têtes des colonnes du tableau du mode liste", () => {
  test("Chaque colonne, dont celle des fiches, a un en-tête non vide", async ({
    page,
  }) => {
    await mockApiAdresse(page)
    await navigateTo(page, "/carte")
    await searchCarteAndWaitForActeurs(page, "auray")
    await switchToListeMode(page)

    const table = page.getByTestId("liste-mode-container").getByRole("table")
    const headers = table.getByRole("columnheader")
    await expect(headers).toHaveCount(4)
    for (const header of await headers.all()) {
      await expect(header).toHaveAccessibleName(/\S/)
    }
    await expect(headers.last()).toHaveAccessibleName("Fiche")
    await expect(headers.last()).toBeVisible()

    const lastHeaderBox = await headers.last().locator("span").boundingBox()
    expect(lastHeaderBox?.width ?? 0).toBeLessThanOrEqual(1)
  })

  test("Sous 768 px, les 4 en-têtes restent exposés aux technologies d'assistance", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await mockApiAdresse(page)
    await navigateTo(page, "/carte")
    await searchCarteAndWaitForActeurs(page, "auray")
    await switchToListeMode(page)

    const table = page.getByTestId("liste-mode-container").getByRole("table")
    await expect(table.getByRole("columnheader")).toHaveCount(4)
    await expect(table.locator("thead")).toHaveCSS("position", "absolute")
    const box = await table.locator("thead").boundingBox()
    expect(box?.width ?? 0).toBeLessThanOrEqual(1)
    expect(box?.height ?? 0).toBeLessThanOrEqual(1)
  })
})
