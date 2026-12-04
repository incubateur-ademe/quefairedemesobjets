import { expect } from "@playwright/test"
import { test } from "./fixtures"
import { mockApiAdresse, navigateTo, searchForAuray } from "./helpers"

const PRODUIT_PAGES = ["/dechet/dechets-alimentaires", "/categories/chaussures/"]

test.describe("♿ RGAA 1.2 — Images de décoration du site", () => {
  test("Les images des fiches produit ont un attribut alt et celles de l'Info-tri sont décoratives", async ({
    page,
  }) => {
    let infotriImages = 0
    for (const path of PRODUIT_PAGES) {
      await navigateTo(page, path)
      const withoutAlt = await page
        .locator("img:not([alt])")
        .evaluateAll((imgs) => imgs.map((img) => img.outerHTML.slice(0, 120)))
      expect(withoutAlt, `img sans alt sur ${path}`).toEqual([])

      const infotri = page.locator("xpath=//div[contains(@class,'qf-h-[80px]')]//img")
      infotriImages += await infotri.count()
      for (const alt of await infotri.evaluateAll((imgs) =>
        imgs.map((img) => img.getAttribute("alt")),
      )) {
        expect(alt).toBe("")
      }
    }
    expect(infotriImages, "des images Info-tri").toBeGreaterThan(0)
  })

  test("Les logos des labels de la modale Filtres de la carte sont décoratifs", async ({
    page,
  }) => {
    await navigateTo(page, "/carte")
    await mockApiAdresse(page)
    await searchForAuray(page)
    await page
      .getByTestId("carte-legend")
      .getByTestId("modal-button-carte:filtres")
      .click()
    const modal = page.getByTestId("modal-carte:filtres")
    await expect(modal).toBeVisible()

    const alts = await page
      .locator("img:not([alt])")
      .evaluateAll((imgs) => imgs.map((img) => img.outerHTML.slice(0, 120)))
    expect(alts).toEqual([])
    const logos = modal.locator("img")
    expect(await logos.count(), "des logos de labels").toBeGreaterThan(0)
    for (const alt of await logos.evaluateAll((imgs) =>
      imgs.map((img) => img.getAttribute("alt")),
    )) {
      expect(alt).toBe("")
    }
  })
})
