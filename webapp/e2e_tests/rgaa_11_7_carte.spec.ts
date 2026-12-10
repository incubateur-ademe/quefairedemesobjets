import { expect, Page } from "@playwright/test"
import { test } from "./fixtures"
import {
  mockApiAdresse,
  navigateTo,
  searchForAuray,
  searchOnProduitPage,
} from "./helpers"

test.use({ locale: "fr-FR" })

async function checkboxGroupNames(page: Page) {
  return page.evaluate(() =>
    [...document.querySelectorAll("fieldset[aria-labelledby]")]
      .filter((fieldset) => fieldset.querySelector("input[type=checkbox]"))
      .map((fieldset) =>
        (fieldset.getAttribute("aria-labelledby") ?? "")
          .split(" ")
          .map((id) => document.getElementById(id)?.textContent ?? "")
          .join(" ")
          .replace(/\s+/g, " ")
          .trim(),
      ),
  )
}

function expectRelevantNames(names: string[]) {
  expect(names.length).toBeGreaterThan(0)
  for (const name of names) {
    expect(name).not.toMatch(/^\(Optionnel\)$/)
    expect(name).not.toBe("")
  }
}

test.describe("♿ RGAA 11.7 — Légendes des groupes de filtres", () => {
  test("Les groupes de cases à cocher de la carte ont un nom pertinent", async ({
    page,
  }) => {
    await navigateTo(page, "/carte")
    await mockApiAdresse(page)
    await searchForAuray(page)

    const legend = page.getByTestId("carte-legend")
    await expect(
      legend.getByRole("group", { name: /^Actions possibles/ }),
    ).toBeVisible()

    await expect(legend.locator("legend")).toBeHidden()

    await legend.getByTestId("modal-button-carte:filtres").click()
    const modal = page.getByTestId("modal-carte:filtres")
    await expect(
      modal.getByRole("group", { name: /^Labels et certifications/ }),
    ).toBeVisible()

    await expect(modal.locator("fieldset legend")).toBeHidden()

    expectRelevantNames(await checkboxGroupNames(page))
  })

  test("Les groupes d'une fiche produit qui intègre la carte ont un nom pertinent", async ({
    page,
  }) => {
    await navigateTo(page, "/categories/chaussures/")
    await searchOnProduitPage(page, "auray")
    expectRelevantNames(await checkboxGroupNames(page))
  })
})
