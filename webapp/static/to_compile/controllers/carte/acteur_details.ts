import PinpointController from "./pinpoint_controller"
import { Controller } from "@hotwired/stimulus"

type DsfrApi = (element: Element) => { collapse: { conceal: () => void } }

const TABBABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select, textarea, summary, [tabindex]:not([tabindex="-1"])'

class ActeurController extends Controller<HTMLDialogElement> {
  static targets = ["content"]
  static values = { mapContainerId: String, modal: Boolean }

  declare readonly mapContainerIdValue: string
  declare readonly modalValue: boolean
  declare readonly contentTarget: HTMLElement

  // Same breakpoint as the `md:` styles that stop the panel from covering the page.
  readonly #coversPage = window.matchMedia("(max-width: 767.98px)")

  #opener: HTMLElement | null = null
  #isSwitchingMode = false

  #shouldBeModal() {
    return this.modalValue || this.#coversPage.matches
  }

  #show() {
    // Reset scroll when jumping from a acteur detail to another.
    this.element.scrollTo(0, 0)
    const active = document.activeElement
    if (active instanceof HTMLElement && !this.element.contains(active)) {
      this.#opener = active
    }
    if (!this.element.open) {
      // The map stays usable next to the panel, unless the panel covers the page.
      if (this.#shouldBeModal()) {
        this.element.showModal()
      } else {
        this.element.show()
      }
    }
    // Move keyboard focus into the panel when it opens
    const closeButton = this.element.querySelector<HTMLElement>(
      "[data-testid='acteur-details-close']",
    )
    if (closeButton) {
      closeButton.focus()
    } else {
      this.element.focus()
    }
  }

  hide(event?: Event) {
    if (this.#isSwitchingMode && event?.type === "close") {
      this.#isSwitchingMode = false
      return
    }
    const shareToggle = this.element.querySelector<HTMLElement>(
      '[aria-controls$="sharePanel"][aria-expanded="true"]',
    )
    const sharePanel = document.getElementById(
      shareToggle?.getAttribute("aria-controls") ?? "",
    )
    const dsfr = (window as unknown as { dsfr?: DsfrApi }).dsfr
    if (event instanceof KeyboardEvent && shareToggle && sharePanel && dsfr) {
      // Escape closes the share panel first, not the whole panel.
      event.preventDefault()
      dsfr(sharePanel).collapse.conceal()
      shareToggle.focus()
      return
    }
    this.element.close()
    PinpointController.clearActivePinpoints()
    if (this.#opener?.isConnected) this.#opener.focus()
    this.#opener = null
  }

  // Keeps Tab and Shift+Tab looping inside the modal panel.
  trapFocus(event: KeyboardEvent) {
    if (event.key !== "Tab" || !this.element.matches(":modal")) return
    const tabbables = [
      ...this.element.querySelectorAll<HTMLElement>(TABBABLE_SELECTOR),
    ].filter(
      (element) =>
        element.checkVisibility({ checkVisibilityCSS: true }) && element.tabIndex >= 0,
    )
    const first = tabbables[0]
    const last = tabbables[tabbables.length - 1]
    if (!first) return

    const isLeavingBackwards = event.shiftKey && document.activeElement === first
    const isLeavingForwards = !event.shiftKey && document.activeElement === last
    if (isLeavingBackwards || isLeavingForwards) {
      event.preventDefault()
      ;(isLeavingBackwards ? last : first).focus()
    }
  }

  #showPanelWhenTurboFrameLoad(event: CustomEvent) {
    // TODO : fetch this variable from template, using turbo_tags.acteur_frame_id
    let acteurDetailTurboFrameId = `${this.mapContainerIdValue}:acteur-detail`

    if (event.target.id === acteurDetailTurboFrameId) {
      this.#show()
      this.#dispatchActeurViewed(event.target as HTMLElement)
    }
  }

  #dispatchActeurViewed(frame: HTMLElement) {
    const article = frame.querySelector<HTMLElement>("article[data-acteur-uuid]")
    if (!article) return
    this.element.dispatchEvent(
      new CustomEvent("acteur-details:viewed", {
        bubbles: true,
        detail: {
          acteurUuid: article.dataset.acteurUuid,
          acteurType: article.dataset.acteurType,
          sources: article.dataset.acteurSources?.split(",").filter(Boolean) ?? [],
        },
      }),
    )
  }

  readonly #onTurboFrameLoad = (event: Event) =>
    this.#showPanelWhenTurboFrameLoad(event as CustomEvent)

  // A dialog cannot change mode while open: reopen it in the mode the new width needs.
  readonly #onCoversPageChange = () => {
    if (
      !this.element.open ||
      this.element.matches(":modal") === this.#shouldBeModal()
    ) {
      return
    }
    const focused = document.activeElement
    this.#isSwitchingMode = true
    this.element.close()
    if (this.#shouldBeModal()) {
      this.element.showModal()
    } else {
      this.element.show()
    }
    if (focused instanceof HTMLElement && this.element.contains(focused)) {
      focused.focus()
    }
  }

  connect() {
    document.addEventListener("turbo:frame-load", this.#onTurboFrameLoad)
    this.#coversPage.addEventListener("change", this.#onCoversPageChange)
  }

  disconnect() {
    this.#coversPage.removeEventListener("change", this.#onCoversPageChange)
    document.removeEventListener("turbo:frame-load", this.#onTurboFrameLoad)
  }
}

export default ActeurController
