import { expect } from "@playwright/test"
import { test } from "./fixtures"
import { navigateTo } from "./helpers"

const HEADER_LOGO_LINK_NAME =
  /^Accueil - Que faire de mes objets.* - ADEME - République française$/i
const PAGE_WITH_VIDEO = "/bonus-reparation/"

test.use({ locale: "fr-FR" })

test.describe("♿ RGAA 6.1 — Intitulés de liens explicites", () => {
  test("Le lien du logo de l'en-tête reprend le texte visible du logo", async ({
    page,
  }) => {
    await navigateTo(page, "/")
    const link = page.getByRole("banner").locator("a[href='/']").first()
    await expect(link).toHaveAccessibleName(HEADER_LOGO_LINK_NAME)
    await expect(link).toHaveAttribute("title", HEADER_LOGO_LINK_NAME)
  })

  test("Le lien du logo de l'en-tête de la carte reprend le texte visible du logo", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await navigateTo(page, "/carte")
    const link = page.getByRole("banner").locator("a[href='/']").first()
    await expect(link).toHaveAccessibleName(HEADER_LOGO_LINK_NAME)
  })

  test("Le lien d'une vidéo intégrée est explicite hors contexte", async ({ page }) => {
    await navigateTo(page, PAGE_WITH_VIDEO)
    const figure = page.locator("figure", { has: page.locator("iframe") }).first()
    const videoTitle = (await figure.locator("iframe").getAttribute("title")) ?? ""
    expect(videoTitle).not.toBe("")

    const link = figure.locator("figcaption a")
    await expect(link).toContainText("Voir sur le site")
    await expect(link).toHaveAccessibleName(
      new RegExp(videoTitle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")),
    )
  })
})
