import { test as base, expect, FrameLocator, Locator, Page } from "@playwright/test"

// Constants
export const TIMEOUT = {
  SHORT: 5000,
  DEFAULT: 10000,
  LONG: 30000,
}
export const SEARCH_INPUT_SELECTOR = "#id_home-search"
export const SEARCH_RESULTS_SELECTOR = "[data-next-autocomplete-target='option'] a"
export const SEARCH_RESULTS_DROPDOWN_SELECTOR =
  "[data-next-autocomplete-target='results']"

// The carte address combobox uses the next-autocomplete pattern: each
// suggestion is a <li role="option"> inside the Turbo Frame listbox.
// The formulaire keeps the legacy AutoCompleteInput (client-side BAN) so
// its options are still `.autocomplete-items div[data-action=...]`.
const CARTE_OPTION_SELECTOR = '[role="option"][data-next-autocomplete-target="option"]'
const LEGACY_OPTION_SELECTOR =
  ".autocomplete-items div[data-action*='address-autocomplete#selectOption']"

/**
 * Navigation helper
 */
export async function navigateTo(page: Page, path: string) {
  await page.goto(path, { waitUntil: "domcontentloaded" })
}

/**
 * Generic autocomplete helper
 * Works with both page and iframe contexts
 */
export async function searchAndSelectAutocomplete(
  context: Page | FrameLocator,
  inputSelector: string,
  searchText: string,
  options: {
    autocompleteSelector?: string
    optionIndex?: number | "first"
    timeout?: number
    parentSelector?: string
    parentLocator?: Locator
  } = {},
) {
  const {
    autocompleteSelector = CARTE_OPTION_SELECTOR,
    optionIndex = "first",
    timeout = TIMEOUT.DEFAULT,
    parentSelector,
    parentLocator,
  } = options

  // Build the input locator with optional parent (parentLocator takes precedence over parentSelector)
  const inputLocator = parentLocator
    ? parentLocator.locator(inputSelector)
    : parentSelector
      ? context.locator(parentSelector).locator(inputSelector)
      : context.locator(inputSelector)

  await inputLocator.click()

  // Clear any existing value first
  await inputLocator.clear()

  // Type the text to trigger autocomplete (more reliable than fill)
  // Use a balanced delay - fast enough to not slow tests, slow enough to trigger events
  await inputLocator.pressSequentially(searchText, { delay: 30 })

  // Build the autocomplete option locator (parentLocator takes precedence over parentSelector)
  const autocompleteLocator = parentLocator
    ? parentLocator.locator(autocompleteSelector)
    : parentSelector
      ? context.locator(parentSelector).locator(autocompleteSelector)
      : context.locator(autocompleteSelector)

  // Wait for an option containing the search text to appear (not just "Autour de moi")
  // This ensures we wait for the API response, not just the default geolocation option
  const optionWithText = autocompleteLocator.filter({ hasText: searchText })
  await expect(optionWithText.first()).toBeVisible({ timeout })

  const optionLocator =
    optionIndex === "first"
      ? optionWithText.first()
      : optionWithText.nth(optionIndex as number)

  await expect(optionLocator).toBeVisible({ timeout })
  await optionLocator.click()
}

/**
 * Address search helpers for specific contexts
 */
export async function searchAddress(
  context: Page | FrameLocator,
  searchText: string,
  formContext: "carte" | "formulaire" = "carte",
  options: {
    optionIndex?: number | "first"
    parentSelector?: string
    parentLocator?: Locator
  } = {},
) {
  const inputSelector =
    formContext === "carte"
      ? '[data-testid="carte-adresse-input"]'
      : '[data-testid="formulaire-adresse-input"]'

  await searchAndSelectAutocomplete(context, inputSelector, searchText, {
    // The formulaire still uses the legacy client-side autocomplete; the
    // carte combobox is the new next-autocomplete pattern (default).
    autocompleteSelector:
      formContext === "formulaire" ? LEGACY_OPTION_SELECTOR : CARTE_OPTION_SELECTOR,
    optionIndex: options.optionIndex ?? "first",
    parentSelector: options.parentSelector,
    parentLocator: options.parentLocator,
  })
}

/**
 * Search for an address in the carte and wait until acteur markers are ready.
 *
 * This is the preferred way to trigger an address search in carte tests because
 * it waits for the right network signal instead of polling the loading spinner:
 *
 * 1. Types the address text into the autocomplete input
 * 2. Registers a response listener BEFORE clicking (avoids race conditions)
 * 3. Clicks the matching suggestion → triggers a Turbo Frame fetch to /carte
 * 4. Awaits the fetch response (identified by the Turbo-Frame request header)
 * 5. Waits for MapLibre to attach .maplibregl-marker to the pinpoint elements
 *
 * Live-confirmed behavior (Playwright MCP exploration):
 * - Selecting an address sends `Turbo-Frame: <map_container_id>` in the request
 * - The response HTML (~365 KB) contains the acteur pinpoints
 * - MapLibre adds .maplibregl-marker directly to each <a data-controller="pinpoint">
 *
 * @param page       - The Playwright Page (used for network interception)
 * @param searchText - Address text to type (e.g. "Auray")
 * @param context    - DOM context for locators: either the Page or an iframe FrameLocator
 * @param options    - parentSelector / parentLocator to scope the input locator
 */
export async function searchCarteAndWaitForActeurs(
  page: Page,
  searchText: string,
  context: Page | FrameLocator = page,
  options: {
    parentSelector?: string
    parentLocator?: Locator
  } = {},
): Promise<void> {
  const inputSelector = '[data-testid="carte-adresse-input"]'
  const autocompleteSelector = CARTE_OPTION_SELECTOR

  // Build the input locator, respecting optional parent scoping
  const inputLocator = options.parentLocator
    ? options.parentLocator.locator(inputSelector)
    : options.parentSelector
      ? context.locator(options.parentSelector).locator(inputSelector)
      : context.locator(inputSelector)

  await inputLocator.click()
  await inputLocator.clear()
  await inputLocator.pressSequentially(searchText, { delay: 30 })

  // Wait for the autocomplete suggestion containing the search text
  const autocompleteLocator = options.parentLocator
    ? options.parentLocator.locator(autocompleteSelector)
    : options.parentSelector
      ? context.locator(options.parentSelector).locator(autocompleteSelector)
      : context.locator(autocompleteSelector)

  const optionWithText = autocompleteLocator.filter({ hasText: searchText })
  await expect(optionWithText.first()).toBeVisible({ timeout: TIMEOUT.DEFAULT })

  // Register the network listener BEFORE clicking to avoid a race condition.
  // The click triggers a Turbo Frame fetch to /carte.
  // We identify the right response by the presence of the Turbo-Frame request header
  // (its value is the map_container_id, e.g. "carte" or a custom id for embedded maps).
  const carteResponsePromise = page.waitForResponse(
    (response) => {
      const turboFrame = response.request().headers()["turbo-frame"]
      return (
        response.url().includes("/carte") &&
        turboFrame !== undefined &&
        turboFrame !== "" &&
        response.status() === 200
      )
    },
    { timeout: TIMEOUT.LONG },
  )

  await optionWithText.first().click()
  await carteResponsePromise

  // Wait for MapLibre to attach .maplibregl-marker to the pinpoint <a> elements.
  // This class is added by MapLibre after reading the rendered Turbo Frame HTML,
  // and signals that the markers are positioned on the map and ready to be clicked.
  const acteurMarkers = context.locator(
    '.maplibregl-marker[data-controller="pinpoint"]:not(#pinpoint-home)',
  )
  await expect(acteurMarkers.first()).toBeAttached({ timeout: TIMEOUT.LONG })
}

/**
 * Specific search helpers for common use cases
 */
export async function searchForAuray(page: Page, parentSelector?: string) {
  await searchCarteAndWaitForActeurs(page, "Auray", page, { parentSelector })
}

export async function searchForAurayInIframe(
  iframe: FrameLocator,
  parentSelector?: string,
  page?: Page,
) {
  // For iframe contexts we still need the top-level page for network interception.
  // If page is not provided we fall back to the loading-spinner approach.
  if (page) {
    await searchCarteAndWaitForActeurs(page, "Auray", iframe, { parentSelector })
  } else {
    await searchAddress(iframe, "Auray", "carte", { parentSelector })
    // Wait for the loading indicator to appear and disappear
    await waitForLoadingComplete(iframe)
  }
}

export async function searchDummyAdresse(page: Page) {
  await searchAddress(page, "10 rue de la paix", "formulaire", { optionIndex: 1 })
}

/**
 * Autocomplete for sous-categorie objet
 */
export async function searchDummySousCategorieObjet(page: Page) {
  await searchAndSelectAutocomplete(
    page,
    "input#id_sous_categorie_objet",
    "chaussures",
    {
      autocompleteSelector:
        "#id_sous_categorie_objetautocomplete-list.autocomplete-items div:first-of-type",
    },
  )
}

/**
 * Modal/Dialog helpers
 */
/**
 * Generic function to open a modal in the page or iframe
 *
 * @param page - Page or FrameLocator context
 * @param options - Configuration options
 * @param options.buttonSelector - Optional: Direct selector for button (e.g., { role: 'button', name: /Filtres/i })
 * @param options.parentTestId - Optional: Parent test ID to scope the button search
 * @param options.buttonDataTestId - Optional: Button's data-testid attribute
 * @param options.modalDataTestId - Modal's data-testid attribute
 * @param options.modalContentSelector - Optional: Selector to wait for modal content
 * @param options.closeModal - Whether to close the modal after opening (default: true)
 * @param options.timeout - Timeout for visibility checks (default: TIMEOUT.DEFAULT)
 */
export async function openModal(
  page: Page | FrameLocator,
  options: {
    buttonSelector?: { role: string; name: RegExp | string }
    parentTestId?: string
    buttonDataTestId?: string
    modalDataTestId: string
    modalContentSelector?: string
    closeModal?: boolean
    timeout?: number
  },
) {
  const {
    buttonSelector,
    parentTestId,
    buttonDataTestId,
    modalDataTestId,
    modalContentSelector = `[data-testid="${modalDataTestId}"] .fr-modal__content .fr-modal__title`,
    closeModal = true,
    timeout = TIMEOUT.DEFAULT,
  } = options

  // Click the button to open modal
  if (buttonSelector) {
    // Use role-based selector (more resilient)
    const button = page.getByRole(buttonSelector.role as any, {
      name: buttonSelector.name,
    })
    await expect(button.first()).toBeVisible({ timeout: TIMEOUT.SHORT })
    await button.first().click()
  } else if (parentTestId && buttonDataTestId) {
    // Use test ID-based selector (more specific)
    await page.getByTestId(parentTestId).getByTestId(buttonDataTestId).click()
  } else {
    throw new Error(
      "Either buttonSelector or (parentTestId + buttonDataTestId) must be provided",
    )
  }

  // Wait for modal to be visible
  await expect(page.locator(modalContentSelector)).toBeVisible({ timeout })

  // Optionally close the modal
  if (closeModal) {
    await page
      .locator(`[data-testid="${modalDataTestId}"] .fr-modal__header button`)
      .click()
    await expect(page.locator(modalContentSelector)).toBeHidden({ timeout })
  }
}

/**
 * Legacy function - kept for backward compatibility
 * Use openModal instead for new code
 */
export async function openAdvancedFilters(
  page: Page | FrameLocator,
  parentTestId = "form-content",
  buttonDataTestId = "advanced-filters",
  modalDataTestId = "advanced-filters-modal",
) {
  await openModal(page, {
    parentTestId,
    buttonDataTestId,
    modalDataTestId,
    closeModal: true,
  })
}

/**
 * View mode switching helpers
 */
export async function switchToListeMode(context: Page | FrameLocator | Locator) {
  const listeButton = context
    .getByTestId("view-mode-nav")
    .getByText("Liste", { exact: true })
  await listeButton.click()

  // Wait for liste mode container to appear (positive signal — more robust under server load)
  await expect(context.getByTestId("liste-mode-container")).toBeVisible({
    timeout: TIMEOUT.LONG,
  })
}

export async function switchToCarteMode(context: Page | FrameLocator) {
  const carteButton = context
    .getByTestId("view-mode-nav")
    .getByText("Carte", { exact: true })
  await carteButton.click()

  // Wait for carte mode to be active - legend should appear
  await expect(context.getByTestId("carte-legend")).toBeVisible({
    timeout: TIMEOUT.DEFAULT,
  })
}

/**
 * Map interaction helpers
 */
export async function moveMap(
  page: Page,
  mapCanvasLocator,
  offsetX = 100,
  offsetY = 100,
) {
  // Get the bounding box of the canvas to calculate drag coordinates
  await expect(mapCanvasLocator).toBeVisible()
  const canvasBoundingBox = await mapCanvasLocator.boundingBox()
  if (!canvasBoundingBox) {
    throw new Error("Canvas bounding box not found")
  }

  // Drag from center to a new position (simulate panning)
  const centerX = canvasBoundingBox.x + canvasBoundingBox.width / 2
  const centerY = canvasBoundingBox.y + canvasBoundingBox.height / 2

  await page.mouse.move(centerX, centerY)
  await page.mouse.down()
  await page.mouse.move(centerX + offsetX, centerY + offsetY, { steps: 10 })
  await page.mouse.up()
}

/**
 * Click on the first acteur marker that is not obstructed by other elements.
 * Cycles through markers and attempts to click each one until successful.
 * Excludes the home marker (#pinpoint-home) which often overlaps acteur markers.
 *
 * For iframe contexts, if all normal clicks fail, falls back to using
 * dispatchEvent on the actual link element inside the marker.
 */
export async function clickFirstClickableActeurMarker(
  context: Page | FrameLocator,
  options: { timeout?: number } = {},
) {
  const { timeout = 2500 } = options

  // Select markers that contain a pinpoint controller link (not the home marker)
  const acteurMarkers = context.locator(
    '.maplibregl-marker[data-controller="pinpoint"]:not(#pinpoint-home)',
  )

  // Wait for at least one marker to appear before attempting clicks
  await expect(acteurMarkers.first()).toBeVisible({ timeout: TIMEOUT.LONG })

  const count = await acteurMarkers.count()

  // We start from the end to ensure markers are not too close to each other
  // because this could be harder for playwright to click
  for (let i = count - 1; i >= 0; i--) {
    const marker = acteurMarkers.nth(i)
    try {
      // Try to click without force - this will fail if element is obstructed
      await marker.click({ timeout })
      await expect(context.locator("#acteurDetailsPanel")).toHaveAttribute(
        "aria-hidden",
        "false",
        { timeout: TIMEOUT.DEFAULT },
      )
      return // Success - exit the function
    } catch {
      // This marker is obstructed, try the next one
      continue
    }
  }

  // If all markers failed with normal click, try using evaluate to trigger click
  // This is a fallback for iframe contexts where overlay detection may fail
  const firstLink = context
    .locator('[data-controller="pinpoint"]:not(#pinpoint-home)')
    .first()

  // Use evaluate to trigger a proper click event that will go through event handlers
  await firstLink.evaluate((el: HTMLElement) => el.click())
  await expect(context.locator("#acteurDetailsPanel")).toHaveAttribute(
    "aria-hidden",
    "false",
    { timeout: TIMEOUT.DEFAULT },
  )
}

/**
 * Loading state helpers
 */
export async function waitForLoadingComplete(
  context: Page | FrameLocator,
  selector = '[data-testid="loading-solutions"]',
) {
  // The spinner may appear briefly or be skipped entirely — only wait for it to be gone
  await expect(context.locator(selector)).toBeHidden({ timeout: TIMEOUT.LONG })
}

/**
 * IFrame helpers
 */
export function getIframe(page: Page, iframeId?: string): FrameLocator {
  if (iframeId) {
    return page.frameLocator(`iframe#${iframeId}`)
  }
  return page.frameLocator("iframe").first()
}

/**
 * Wait until iframe-resizer has replaced the initial `100vh` height of the
 * iframe with the content height in px.
 *
 * Before that first resize the iframe is shorter than its content, so scrolling
 * an element into view (explicitly or through Playwright's click actionability)
 * scrolls the child document instead of the parent page. iframe-resizer then
 * measures the content with that scroll offset applied, sets a too-small
 * height, and the frame keeps moving on every later scroll: clicks land on the
 * wrong element and Playwright reports "element is not stable".
 */
export async function waitForIframeResize(page: Page, iframeId: string): Promise<void> {
  await expect
    .poll(() => page.locator(`iframe#${iframeId}`).evaluate((el) => el.style.height), {
      timeout: TIMEOUT.DEFAULT,
    })
    .toMatch(/px$/)
}

/**
 * SessionStorage helpers
 * keyToWaitFor is a sessionStorage key that should be defined before the sessionStorage
 * is returned. This helps rely on the auto-wait features of playwright where
 * the sessionStorage set might be async.
 */
export async function getSessionStorage(page: Page, keyToWaitFor?: string) {
  if (keyToWaitFor) {
    await page.waitForFunction(
      (keyToWaitFor) => window.sessionStorage.getItem(keyToWaitFor) !== null,
      keyToWaitFor,
    )
  }
  return await page.evaluate(() => window.sessionStorage)
}

export async function getSessionStorageValue(page: Page, key: string) {
  const sessionStorage = await getSessionStorage(page)
  return sessionStorage[key]
}

export async function expectSessionStorage(
  page: Page,
  key: string,
  expectedValue: string,
) {
  const value = await getSessionStorageValue(page, key)
  expect(value).toBe(expectedValue)
}
/**
 * Helper function to open filtres modal in iframe context and keep it open
 */
export async function openFiltresModal(iframe: ReturnType<typeof getIframe>) {
  await openModal(iframe, {
    buttonSelector: { role: "button", name: /Filtres/i },
    modalDataTestId: "modal-carte:filtres",
    // Use a partial selector that matches any prefix (carte_filtres-bonus, test-xxx_filtres-bonus, etc.)
    modalContentSelector: 'input[name$="_filtres-bonus"]',
    closeModal: false, // Keep modal open so we can check fields
  })
}

export async function searchOnProduitPage(page: Page, searchedAddress: string) {
  try {
    const mauvaisEtatPanel = page.locator("#mauvais-etat-panel")
    await expect(mauvaisEtatPanel).toBeAttached({ timeout: 1000 })
    await searchCarteAndWaitForActeurs(page, searchedAddress, page, {
      parentLocator: mauvaisEtatPanel,
    })
  } catch {
    const someWagtailCarteBlock = page
      .locator(".cmsfr-block-carte turbo-frame[data-testid=carte]")
      .first()
    await expect(someWagtailCarteBlock).toBeAttached({ timeout: 1000 })
    await searchCarteAndWaitForActeurs(page, searchedAddress, page, {
      parentLocator: someWagtailCarteBlock,
    })
  }
}

// Each keystroke triggers its own Turbo Frame load (no debounce, no request
// cancellation client-side — see next_autocomplete_controller.ts), so typing
// a multi-character query fires one overlapping request per character. When
// `page` is given, arms a wait for the response to the *final* query before
// typing, so waitForResults below can't observe a stale, not-yet-replaced
// result set from an earlier keystroke.
export async function typeSearchQuery(
  locator: Locator | Page | FrameLocator,
  query: string,
  page?: Page,
) {
  const responsePromise = page?.waitForResponse(
    (response) =>
      response.url().includes("/autocomplete-search") &&
      new URL(response.url()).searchParams.get("q") === query,
    { timeout: TIMEOUT.DEFAULT },
  )
  // After the network response lands, wait for Turbo to finish processing
  // the frame swap so `waitForResults` doesn't observe a still-busy frame
  // with `Chargement...` (aria-busy) and no options in the DOM yet.
  const frameReadyPromise = page?.waitForFunction(
    () =>
      !document
        .querySelector('[data-next-autocomplete-target="results"]')
        ?.hasAttribute("busy"),
    { timeout: TIMEOUT.DEFAULT },
  )
  const searchInput = locator.locator(SEARCH_INPUT_SELECTOR)
  await searchInput.scrollIntoViewIfNeeded()
  await searchInput.click()
  await searchInput.fill("")
  await searchInput.pressSequentially(query, { delay: 100 })
  await responsePromise
  await frameReadyPromise
}

export async function waitForResults(locator: Locator | Page | FrameLocator) {
  const results = locator.locator(SEARCH_RESULTS_SELECTOR)
  await expect(results.first()).toBeVisible({ timeout: TIMEOUT.DEFAULT })
  return results
}

// The e2e sample database only has places around Auray and Montbéliard.
// Their coordinates are the ones of the BAN fixtures (fixtures/ban/).
export const AURAY = { latitude: 47.668099, longitude: -2.990838 }
export const MONTBELIARD = { latitude: 47.508197, longitude: 6.794689 }
// What the BAN answers when it reverse geocodes AURAY.
export const AURAY_REVERSE_LABEL = "56400 Auray"

/** Types in an assistant combobox (`recherche-objet`, `recherche-adresse`)
 * and clicks the suggestion. */
export async function chooseSuggestion(
  context: Page | FrameLocator,
  field: string,
  text: string,
  option: string,
): Promise<void> {
  await context.locator(`#${field}-champ`).fill(text)
  await context
    .locator(`#${field}-liste [role=option]`, { hasText: option })
    .first()
    .click()
}

export async function pinpointUuids(context: Page | FrameLocator): Promise<string[]> {
  const pinpoints = context.locator(".qfa-pinpoint:not(.qfa-pinpoint--address)")
  await pinpoints.first().waitFor({ state: "attached" })
  return pinpoints.evaluateAll<string[], HTMLElement>((nodes) =>
    nodes.map((node) => node.dataset.uuid ?? ""),
  )
}

/** The uuids of the next `lieux.geojson` response whose URL matches. */
export async function waitForLieux(page: Page, matches: (url: string) => boolean) {
  const response = await page.waitForResponse(
    (r) => r.url().includes("lieux.geojson") && matches(r.url()),
  )
  const { features } = (await response.json()) as {
    features: { properties: { uuid: string } }[]
  }
  return features.map((feature) => feature.properties.uuid)
}

export async function dragAssistantMap(
  page: Page,
  dx: number,
  dy: number,
): Promise<void> {
  // The map only listens to its moves once loaded.
  await page.waitForFunction(() =>
    (
      document.getElementById("assistant-carte-canvas") as unknown as {
        assistantMap?: { map: { loaded(): boolean } }
      }
    )?.assistantMap?.map.loaded(),
  )
  const box = await page.locator(".qfa-carte__canvas").boundingBox()
  if (!box) throw new Error("The map canvas is not rendered")
  const x = box.x + box.width / 2
  const y = box.y + box.height / 2
  await page.mouse.move(x, y)
  await page.mouse.down()
  await page.mouse.move(x + dx, y + dy, { steps: 10 })
  await page.mouse.up()
}
