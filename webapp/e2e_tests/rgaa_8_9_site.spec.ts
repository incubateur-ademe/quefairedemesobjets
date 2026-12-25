import { expect } from "@playwright/test"
import { test } from "./fixtures"
import { navigateTo } from "./helpers"

test.describe("♿ RGAA 8.9 — Balises non utilisées à des fins de présentation", () => {
  test("Accueil : un badge seul n'est pas dans une liste", async ({ page }) => {
    await navigateTo(page, "/")

    const groups = page.locator(".fr-card__header .fr-badges-group")
    expect(await groups.count()).toBeGreaterThan(0)

    const singleItemLists = await page
      .locator("ul.fr-badges-group")
      .evaluateAll(
        (lists) =>
          lists.filter((list) => list.querySelectorAll(":scope > li").length < 2)
            .length,
      )
    expect(singleItemLists).toBe(0)

    await expect(
      page.locator(".fr-card__header .fr-badges-group:not(ul) > p.fr-badge").first(),
    ).toBeVisible()
  })

  test("Fiche catégorie : un badge seul n'est pas dans une liste", async ({ page }) => {
    await navigateTo(page, "/categories/chaussures/")

    const badges = page.locator(".fr-badges-group .fr-badge")
    expect(await badges.count()).toBeGreaterThan(0)
    const singleItemLists = await page
      .locator("ul.fr-badges-group")
      .evaluateAll(
        (lists) =>
          lists.filter((list) => list.querySelectorAll(":scope > li").length < 2)
            .length,
      )
    expect(singleItemLists).toBe(0)
  })
})
