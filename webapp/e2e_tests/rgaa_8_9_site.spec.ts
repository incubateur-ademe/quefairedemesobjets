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

    const badges = page.locator(".fr-badge-group .fr-badge")
    expect(await badges.count()).toBeGreaterThan(0)
    const singleItemLists = await page
      .locator("ul.fr-badge-group")
      .evaluateAll(
        (lists) =>
          lists.filter((list) => list.querySelectorAll(":scope > li").length < 2)
            .length,
      )
    expect(singleItemLists).toBe(0)
  })

  test("Fiche produit : les textes des sections sont dans des paragraphes", async ({
    page,
  }) => {
    await navigateTo(page, "/dechet/vaisselle-jetable/")

    for (const title of ["Que va-t-il devenir ?", "Comment consommer responsable ?"]) {
      const content = page.locator(`div[id="${title}"] > div`)
      await expect(content).toHaveCount(1)
      const looseText = await content.evaluate(
        (el) =>
          Array.from(el.childNodes).filter(
            (node) =>
              (node.nodeType === Node.TEXT_NODE && node.textContent?.trim()) ||
              (node instanceof HTMLElement && node.tagName === "BR"),
          ).length,
      )
      expect(looseText, title).toBe(0)
      expect(await content.locator("> p").count(), title).toBeGreaterThan(0)
    }
  })

  test("Fiche produit : la section « Qu'est-ce que j'en fais » n'utilise pas de <br> pour séparer ses paragraphes", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await navigateTo(page, "/dechet/vaisselle-jetable/")

    const section = page.locator("#qu-est-ce-que-j-en-fais")
    await expect(section.locator("br")).toHaveCount(0)
    const styles = await section.locator("p, li").evaluateAll((elements) =>
      elements.map((element) => {
        const { fontSize, lineHeight, marginBottom } = getComputedStyle(element)
        return { tag: element.tagName, fontSize, lineHeight, marginBottom }
      }),
    )
    expect(styles[0]).toEqual({
      tag: "P",
      fontSize: "18px",
      lineHeight: "28px",
      marginBottom: "24px",
    })
    for (const { fontSize } of styles) expect(fontSize).toBe("18px")
  })

  test("Fiche produit : les éléments de liste restent espacés", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 900 })
    await navigateTo(page, "/dechet/vaisselle-jetable/")

    const items = page.locator("#qu-est-ce-que-j-en-fais li")
    expect(await items.count()).toBeGreaterThan(1)
    const gaps = await items.evaluateAll((elements) =>
      elements
        .slice(0, -1)
        .map((element, index) =>
          Math.round(
            elements[index + 1].getBoundingClientRect().top -
              element.getBoundingClientRect().bottom,
          ),
        ),
    )
    for (const gap of gaps) expect(gap).toBeGreaterThanOrEqual(8)
  })
})
