import { expect } from "@playwright/test"
import { test } from "./fixtures"
import {
  mockApiAdresse,
  navigateTo,
  searchCarteAndWaitForActeurs,
  switchToListeMode,
} from "./helpers"

test.describe("♿ RGAA 8.9 — Date de mise à jour de la fiche d'un lieu", () => {
  test("La date de mise à jour est un paragraphe, sans changer son rendu visuel", async ({
    page,
  }) => {
    await mockApiAdresse(page)
    await navigateTo(page, "/carte")
    await searchCarteAndWaitForActeurs(page, "auray")
    await switchToListeMode(page)

    await page.getByTestId("voir-la-fiche").first().click()
    const fiche = page.locator("#acteurDetailsPanel")
    const updated = fiche.getByText(/^\s*Mis à jour le/)
    await expect(updated).toBeVisible()
    await expect(updated).toHaveJSProperty("tagName", "P")

    const style = await updated.evaluate((el) => {
      const computed = getComputedStyle(el)
      return {
        margin: computed.margin,
        fontSize: computed.fontSize,
        lineHeight: computed.lineHeight,
        color: computed.color,
        textAlign: computed.textAlign,
      }
    })
    const parentStyle = await updated.evaluate((el) => {
      const computed = getComputedStyle(el.parentElement as HTMLElement)
      return {
        fontSize: computed.fontSize,
        lineHeight: computed.lineHeight,
        color: computed.color,
      }
    })
    expect(style.margin).toBe("0px")
    expect(style.textAlign).toBe("right")
    expect(style.fontSize).toBe(parentStyle.fontSize)
    expect(style.lineHeight).toBe(parentStyle.lineHeight)
    expect(style.color).toBe(parentStyle.color)
  })
})
