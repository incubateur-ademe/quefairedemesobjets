import { expect, Page } from "@playwright/test"
import { test } from "./fixtures"
import { navigateTo, TIMEOUT } from "./helpers"

test.use({ locale: "fr-FR" })

const TEXT_SPACING = `
  * {
    line-height: 1.5 !important;
    letter-spacing: 0.12em !important;
    word-spacing: 0.16em !important;
  }
  p {
    margin-bottom: 2em !important;
  }
`

async function applyTextSpacing(page: Page) {
  await page.addStyleTag({ content: TEXT_SPACING })
}

async function horizontalOverflow(page: Page) {
  return page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
}

async function textsBeyondViewport(page: Page, selector: string) {
  return page.evaluate((scope) => {
    const viewportWidth = document.documentElement.clientWidth
    return Array.from(document.querySelectorAll<HTMLElement>(scope))
      .filter((element) => element.getClientRects().length > 0)
      .filter((element) => element.getBoundingClientRect().right > viewportWidth + 1)
      .map((element) => element.outerHTML.slice(0, 100))
  }, selector)
}

async function placeholderOverflow(page: Page, selector: string) {
  return page.evaluate((inputSelector) => {
    const input = document.querySelector<HTMLInputElement>(inputSelector)
    if (!input) return null
    const style = getComputedStyle(input)
    const probe = document.createElement("span")
    probe.textContent = input.placeholder
    probe.style.cssText = `position:absolute;visibility:hidden;white-space:nowrap;font:${style.font};letter-spacing:${style.letterSpacing};word-spacing:${style.wordSpacing}`
    document.body.appendChild(probe)
    const textWidth = probe.getBoundingClientRect().width
    probe.remove()
    const padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)
    return Math.ceil(textWidth - (input.clientWidth - padding))
  }, selector)
}

test.describe("♿ RGAA 10.12 — Espacement du texte du site", () => {
  for (const width of [1280, 1024]) {
    test(`Le placeholder de la recherche de l'en-tête n'est pas coupé à ${width}px`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 })
      await navigateTo(page, "/categories/chaussures/")
      await applyTextSpacing(page)
      const overflow = await placeholderOverflow(page, "#id_header-autocomplete-search")
      expect(overflow).not.toBeNull()
      expect(overflow).toBeLessThanOrEqual(0)
      expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0)
    })
  }

  test("Le logo de l'accueil ne déborde pas à 320px", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 800 })
    await navigateTo(page, "/")
    await applyTextSpacing(page)
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0)
    expect(await textsBeyondViewport(page, "main h1")).toEqual([])
  })

  test("Le formulaire à 390px n'est pas rogné", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await navigateTo(page, "/formulaire")
    await applyTextSpacing(page)
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0)
    expect(
      await textsBeyondViewport(
        page,
        "form input, form select, form label, form button, form legend",
      ),
    ).toEqual([])
  })

  // `fixme` cases: the placeholder is wider than the field once the spacings apply
  // (measured overflow in px). The wording is the client's call.
  const placeholderCases = [
    {
      label: "de la recherche de l'accueil",
      path: "/",
      selector: "#id_home-search",
      overflow: { 390: 82, 320: 152 },
    },
    {
      label: "du champ adresse de la carte",
      path: "/carte",
      selector: '[data-testid="carte-adresse-input"]',
      overflow: { 390: 0, 320: 68 },
    },
    {
      label: "du champ adresse de la carte d'une fiche",
      path: "/categories/chaussures/",
      selector: '[data-testid="carte-adresse-input"]',
      overflow: { 390: 28, 320: 98 },
    },
  ]

  for (const { label, path, selector, overflow } of placeholderCases) {
    for (const width of [390, 320] as const) {
      const run = overflow[width] > 0 ? test.fixme : test
      run(
        `Le placeholder ${label} n'est pas coupé à ${width}px${overflow[width] > 0 ? ` (aujourd'hui ${overflow[width]}px de trop)` : ""}`,
        async ({ page }) => {
          await page.setViewportSize({ width, height: 844 })
          await navigateTo(page, path)
          for (const carteFrame of await page
            .locator('turbo-frame[data-testid="carte"]')
            .all()) {
            await expect(carteFrame).toHaveAttribute("complete", "", {
              timeout: TIMEOUT.DEFAULT,
            })
          }
          await applyTextSpacing(page)
          expect(await placeholderOverflow(page, selector)).toBeLessThanOrEqual(0)
        },
      )
    }
  }
})
