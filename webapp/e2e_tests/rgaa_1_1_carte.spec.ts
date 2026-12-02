import { expect, Page } from "@playwright/test"
import { test } from "./fixtures"
import { getIframe, navigateTo } from "./helpers"

const HOME_LINK_NAME = /^Accueil — Que faire de mes objets/i

async function expectLogoToBeRenderedAsHomeLink(page: Page, logoShouldShow: boolean) {
  const logo = page.locator("#logo")
  if (logoShouldShow) await expect(logo).toBeVisible()
  else await expect(logo).toBeHidden()

  const homeLinks = page.getByRole("banner").getByRole("link", { name: HOME_LINK_NAME })
  await expect(homeLinks).toHaveCount(logoShouldShow ? 1 : 0)
  if (!logoShouldShow) return
  await expect(homeLinks).toHaveAttribute("href", "/")
  await expect(homeLinks.locator("svg:not([aria-hidden='true'])")).toHaveCount(0)
}

test.describe("♿ RGAA 1.1 — Logo de l'en-tête de la carte", () => {
  test("Le logo est restitué par un lien vers l'accueil quand il est affiché", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await navigateTo(page, "/carte")
    await expectLogoToBeRenderedAsHomeLink(page, true)

    await page.setViewportSize({ width: 390, height: 900 })
    await navigateTo(page, "/carte")
    await expectLogoToBeRenderedAsHomeLink(page, false)
  })

  test("Carte en iframe : le logo affiché est aussi un lien vers l'accueil", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await navigateTo(page, "/carte?iframe=1")
    await expectLogoToBeRenderedAsHomeLink(page, true)
  })

  test("Carte dans une iframe d'un site tiers : le lien du logo s'ouvre dans la fenêtre du haut", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await navigateTo(page, "/lookbook/preview/iframe/carte")
    const logoLink = getIframe(page, "carte").locator("#logo a")
    await expect(logoLink).toHaveAttribute("target", "_top")
    await expect(logoLink).toHaveAttribute("data-turbo-frame", "_top")
  })

  test("Le clic sur le logo ouvre la page d'accueil hors du turbo-frame de la carte", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await navigateTo(page, "/carte")
    await page.locator("#logo a").click()
    await expect(page).toHaveURL(/\/$/)
    await expect(page.getByText("Content missing")).toHaveCount(0)
    await expect(page.locator("#logo")).toHaveCount(0)
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible()
  })
})
