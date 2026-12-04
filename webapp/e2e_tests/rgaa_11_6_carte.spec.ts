import { expect } from "@playwright/test"
import { test } from "./fixtures"
import { navigateTo } from "./helpers"

test.describe("♿ RGAA 11.6 — Légende du choix carte ou liste", () => {
  test("Le groupe Carte / Liste a une légende masquée, distincte du nom de la navigation", async ({
    page,
  }) => {
    await navigateTo(page, "/carte")

    const nav = page.getByRole("navigation", { name: "Mode d'affichage" })
    const group = nav.getByRole("group", { name: "Affichage des résultats" })
    await expect(group).toHaveCount(1)
    await expect(group.getByRole("radio")).toHaveCount(2)
    await expect(group.getByRole("radio", { name: "Carte" })).toBeChecked()

    const legend = group.locator("legend")
    const box = await legend.boundingBox()
    expect(box?.width ?? 0).toBeLessThanOrEqual(1)
    expect(box?.height ?? 0).toBeLessThanOrEqual(1)
  })

  test("Les deux contrôles segmentés du formulaire ont une légende masquée", async ({
    page,
  }) => {
    await navigateTo(page, "/formulaire")

    const solutionType = page.getByRole("group", { name: "Type de solution" })
    await expect(solutionType.getByRole("radio")).toHaveCount(2)
    await expect(solutionType.getByRole("radio", { name: "À proximité" })).toBeChecked()
    await expect(solutionType.getByRole("radio", { name: "En ligne" })).toBeAttached()

    const need = page.getByRole("group", { name: "Votre besoin" })
    await expect(need.getByRole("radio")).toHaveCount(2)
    await expect(need.getByRole("radio", { name: "J'ai un objet" })).toBeAttached()
    await expect(
      need.getByRole("radio", { name: "Je recherche un objet" }),
    ).toBeAttached()

    for (const group of [solutionType, need]) {
      const box = await group.locator("legend").boundingBox()
      expect(box?.width ?? 0).toBeLessThanOrEqual(1)
      expect(box?.height ?? 0).toBeLessThanOrEqual(1)
    }
  })
})
