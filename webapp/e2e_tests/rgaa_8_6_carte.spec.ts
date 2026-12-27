import { expect } from "@playwright/test"
import { test } from "./fixtures"
import { navigateTo } from "./helpers"

const SITE_NAME = "Que faire de mes objets et déchets"

test.describe("♿ RGAA 8.6 — Titre de page pertinent", () => {
  test("La carte a un titre propre, direct ou en iframe", async ({ page }) => {
    for (const path of ["/carte", "/carte?iframe=1"]) {
      await navigateTo(page, path)
      await expect(page).toHaveTitle(`Carte interactive - ${SITE_NAME}`)
    }
  })

  test("Le formulaire a un titre propre, direct ou en iframe", async ({ page }) => {
    for (const path of ["/formulaire", "/formulaire?iframe=1"]) {
      await navigateTo(page, path)
      await expect(page).toHaveTitle(`Formulaire de recherche - ${SITE_NAME}`)
    }
  })

  test("Une fiche produit gardant une carte garde son propre titre", async ({
    page,
  }) => {
    await navigateTo(page, "/dechet/dechets-alimentaires")
    const carte = page.getByTestId("carte")
    await carte.scrollIntoViewIfNeeded()
    await expect(carte).toHaveAttribute("complete", "")
    await expect(carte.locator("#view-mode-nav")).toBeAttached()
    await expect(page).not.toHaveTitle(/Carte interactive|Formulaire de recherche/)
    await expect(page).toHaveTitle(/\S/)
  })
})
