import {
  buildAndInsertIframeFrom,
  getIframeAttributesAndExtra,
} from "../js/iframe_functions"
import { INFOTRI_OUVRIR_ASSISTANT } from "./helpers"

const ASSISTANT_DIALOG_ID = "quefairedemesdechets-infotri-assistant"
const ASSISTANT_FICHE = "vetements"
const ASSISTANT_TITLE = "L'assistant au tri, à la réparation et au réemploi"
// Inline styles: the host page's stylesheet is unknown.
const DIALOG_STYLE =
  "width: min(48rem, 100vw - 2rem); max-width: none; padding: 0; border: 0; border-radius: 8px;"
const CLOSE_BUTTON_STYLE =
  "display: block; margin: 0 0 0 auto; padding: 0.5rem 1rem; border: 0; background: none; color: inherit; font: inherit; cursor: pointer;"
// Leaves room for the close button within the dialog's default max-height.
const ASSISTANT_HEIGHT = "calc(100dvh - 8rem)"

/**
 * The assistant in a modal of the host page: the Info-tri iframe is too small
 * to hold it. Unlike the embedded assistant, its iframe has a fixed height and
 * scrolls by itself.
 */
function buildAssistantDialog(): HTMLDialogElement {
  const dialog = document.createElement("dialog")
  dialog.id = ASSISTANT_DIALOG_ID
  dialog.setAttribute("aria-label", ASSISTANT_TITLE)
  dialog.setAttribute("style", DIALOG_STYLE)

  const closeButton = document.createElement("button")
  closeButton.type = "button"
  closeButton.textContent = "Fermer"
  closeButton.setAttribute("style", CLOSE_BUTTON_STYLE)
  closeButton.addEventListener("click", () => dialog.close())

  // Only its dataset is read: the route and URL parameters of the assistant.
  const settings = document.createElement("script")
  settings.dataset.objet = ASSISTANT_FICHE
  settings.dataset.outil = "infotri"
  const [attributes] = getIframeAttributesAndExtra(settings, "dechet", {
    height: ASSISTANT_HEIGHT,
  })
  const iframe = document.createElement("iframe")
  for (const [name, value] of Object.entries({ ...attributes, scrolling: "auto" })) {
    iframe.setAttribute(name, value)
  }
  iframe.id = `${ASSISTANT_DIALOG_ID}-iframe`
  // A modal is in the viewport as soon as it opens: the assistant counts its view.
  iframe.addEventListener("load", () =>
    iframe.contentWindow?.postMessage({ type: "iframe_in_viewport" }, "*"),
  )

  dialog.append(closeButton, iframe)
  document.body.append(dialog)
  return dialog
}

function openAssistant() {
  const dialog =
    (document.getElementById(ASSISTANT_DIALOG_ID) as HTMLDialogElement | null) ??
    buildAssistantDialog()
  dialog.showModal()
}

const setupIframe = () => {
  // Add iFrame just after the script tag
  const scriptTag = document.currentScript as HTMLScriptElement

  // Parse the config string into individual dataset attributes
  // This allows iframe_functions to process them uniformly
  const config = scriptTag?.dataset?.config || ""
  if (config) {
    const params = new URLSearchParams(config)
    // Transfer each param from config string to individual dataset attributes
    params.forEach((value, key) => {
      scriptTag.dataset[key] = value
    })
  }
  // Tells the Info-tri that this script opens the assistant when it asks to.
  scriptTag.dataset.modale = "1"

  const [iframeAttributes, iframeExtraAttributes] = getIframeAttributesAndExtra(
    scriptTag,
    "infotri/embed",
    { useAutoHeight: true, iframeId: "infotri" },
  )

  buildAndInsertIframeFrom(iframeAttributes, iframeExtraAttributes, scriptTag, "", {
    useIframeResizer: true,
    resizerOptions: {
      id: "quefairedemesdechets-infotri",
    },
  })

  // Inserted right after the script tag, before any await.
  const infotri = scriptTag.nextElementSibling as HTMLIFrameElement
  window.addEventListener("message", (event: MessageEvent) => {
    if (event.source !== infotri.contentWindow) return
    if (event.data?.type !== INFOTRI_OUVRIR_ASSISTANT) return
    openAssistant()
  })
}

setupIframe()
