import { expect } from "@playwright/test"
import { test } from "./fixtures"
import { navigateTo } from "./helpers"

test.describe("♿ RGAA 7.1 — Notes de bas de page accessibles", () => {
  test("La page Déchets alimentaires expose des notes de bas de page accessibles", async ({
    page,
  }) => {
    await navigateTo(page, "/categories/biodechets/dechets-alimentaires/")

    const calls = page.getByRole("link", { name: "Note de bas de page 1" })
    await expect(calls).toHaveCount(2)
    for (const call of await calls.all()) {
      await expect(call).toHaveAttribute("href", "#note-1")
      await expect(call).toHaveAttribute("aria-describedby", "note-1")
      await expect(call).toHaveText("1")
      expect(await call.evaluate((el) => el.parentElement?.tagName)).toBe("SUP")
    }
    await expect(calls.first()).toHaveAttribute("id", "appel-note-1")

    const note = page.locator("ol > li#note-1")
    await expect(note).toHaveAttribute("tabindex", "-1")
    await expect(note).toContainText("Librairie ADEME")

    const backLink = note.getByRole("link", { name: "[1] retour au texte" })
    await expect(backLink).toHaveText("[1]")
    await expect(backLink).toHaveAttribute("href", "#appel-note-1")

    await calls.first().click()
    await expect(page).toHaveURL(/#note-1$/)
    await backLink.click()
    await expect(page).toHaveURL(/#appel-note-1$/)
  })

  test("Poêles et casseroles : chaque lien vers une note a une cible", async ({
    page,
  }) => {
    await navigateTo(page, "/categories/poeles-et-casseroles/")

    const hrefs = await page
      .locator('main a[href^="#note-"]')
      .evaluateAll((links) => links.map((link) => link.getAttribute("href") ?? ""))
    expect(hrefs.length).toBeGreaterThan(0)
    for (const href of hrefs) {
      await expect(page.locator(`[id="${href.slice(1)}"]`), href).toHaveCount(1)
    }
  })

  test("Poêles et casseroles : le retour d'une note ouvre l'accordéon qui contient l'appel", async ({
    page,
  }) => {
    await navigateTo(page, "/categories/poeles-et-casseroles/")

    const call = page.locator("#appel-note-2")
    await expect(call).toBeHidden()

    const backLink = page.locator("li#note-2").getByRole("link", {
      name: "[2] retour au texte",
    })
    await backLink.focus()
    await page.keyboard.press("Enter")

    await expect(call).toBeFocused()
    await expect(call).toBeInViewport()
  })
})
