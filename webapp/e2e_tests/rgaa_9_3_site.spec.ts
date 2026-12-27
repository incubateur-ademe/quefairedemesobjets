import { expect } from "@playwright/test"
import { test } from "./fixtures"
import { navigateTo } from "./helpers"

test.describe("♿ RGAA 9.3 — Listes correctement structurées", () => {
  test("La page Déchets alimentaires expose ses puces en listes", async ({ page }) => {
    await navigateTo(page, "/categories/biodechets/dechets-alimentaires/")

    const lists = [
      ["À composter", 3],
      ["A composter en petites quantités", 4],
      ["À ne pas composter", 3],
    ] as const

    for (const [title, count] of lists) {
      const card = page.locator(".fr-card", {
        has: page.getByRole("heading", { name: title, exact: true }),
      })
      const list = card.getByRole("list")
      await expect(list).toHaveCount(1)
      await expect(list.getByRole("listitem")).toHaveCount(count)
    }

    const paragraphsAsBullets = page.locator(
      "p.fr-card__desc:is(:has-text('✅'), :has-text('🟠'), :has-text('‼️'))",
    )
    await expect(paragraphsAsBullets).toHaveCount(0)
  })

  test("La page Ordinateur expose ses puces ➡️ en liste", async ({ page }) => {
    await navigateTo(
      page,
      "/categories/equipements-electriques-electroniques-deee/ordinateur-materiel-informatique/",
    )

    const card = page.locator(".fr-card", {
      has: page.getByRole("heading", { name: "Maximiser la durée de vie" }),
    })
    const items = card.locator("ul.fr-card__desc").getByRole("listitem")
    expect(await items.filter({ hasText: "➡" }).count()).toBeGreaterThan(1)
    await expect(card.locator("p", { hasText: "➡" })).toHaveCount(0)
  })

  test("La page famille Vêtements expose ses notes de bas de page en liste ordonnée", async ({
    page,
  }) => {
    await navigateTo(page, "/categories/vetements/")

    const notes = page.getByRole("list", { name: "Notes de bas de page" })
    await expect(notes).toHaveCount(1)
    expect(await notes.evaluate((el) => el.tagName)).toBe("OL")
    await expect(notes.getByRole("listitem")).toHaveCount(2)
  })

  test("La page Emballages en bois expose ses puces tiret en liste", async ({
    page,
  }) => {
    await navigateTo(page, "/categories/emballages/emballages-en-bois/")

    const lists = page.locator("main ul", {
      has: page.getByRole("listitem").filter({ hasText: /^- Privilégier/ }),
    })
    await expect(lists).toHaveCount(1)
    await expect(lists.first().getByRole("listitem")).toHaveCount(3)
    await expect(page.locator("main p", { hasText: /^- / })).toHaveCount(0)
  })
})
