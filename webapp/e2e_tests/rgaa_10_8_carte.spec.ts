import { expect } from "@playwright/test"
import { test } from "./fixtures"
import { navigateTo, switchToListeMode } from "./helpers"

test.describe("♿ RGAA 10.8 — Mode liste sans résultat", () => {
  test("Le message de l'illustration est restitué en texte, l'illustration reste décorative", async ({
    page,
  }) => {
    await navigateTo(page, "/carte")
    await switchToListeMode(page)

    const liste = page.getByRole("region", { name: "Liste des solutions" })
    await expect(liste.locator("svg[width='482'][aria-hidden='true']")).toBeVisible()
    await expect(liste).toContainText(
      "Nous n'avons pas trouvé de lieux pour votre recherche. Essayez avec une autre adresse ou avec d'autres filtres pour obtenir des résultats.",
    )

    const message = liste.getByText("Nous n'avons pas trouvé de lieux")
    const box = await message.boundingBox()
    expect(box?.width ?? 0).toBeLessThanOrEqual(1)
    expect(box?.height ?? 0).toBeLessThanOrEqual(1)
  })
})
