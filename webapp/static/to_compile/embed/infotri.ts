import {
  buildAndInsertIframeFrom,
  getIframeAttributesAndExtra,
} from "../js/iframe_functions"
import { INFOTRI_OUVRIR_ASSISTANT } from "./helpers"

const ASSISTANT_DIALOG_ID = "quefairedemesdechets-infotri-assistant"
const ASSISTANT_FICHE = "vetements"
const ASSISTANT_TITLE = "L'assistant au tri, à la réparation et au réemploi"
// Scoped by id: the host page's stylesheet is unknown.
// The assistant and its backlink scroll together, under the close button. On
// desktop, the total stays within the dialog's default max-height.
const DIALOG_CSS = `
#${ASSISTANT_DIALOG_ID} {
  box-sizing: border-box;
  width: min(48rem, 100vw - 2rem);
  max-width: none;
  padding: 24px 32px;
  border: 0;
  border-radius: 0;
}
#${ASSISTANT_DIALOG_ID} > div {
  display: flex;
  flex-direction: column;
  height: calc(100dvh - 8.5rem);
}
#${ASSISTANT_DIALOG_ID} > div > button {
  align-self: flex-end;
  margin: 0 0 24px;
  padding: 0.5rem 1rem;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
#${ASSISTANT_DIALOG_ID} > div > div {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}
@media (max-width: 767px) {
  #${ASSISTANT_DIALOG_ID} {
    width: 100%;
    max-height: none;
    margin: 0;
    padding: 0;
  }
  #${ASSISTANT_DIALOG_ID} > div {
    height: 100dvh;
  }
}
`

/**
 * The assistant in a modal of the host page: the Info-tri iframe is too small
 * to hold it.
 */
function buildAssistantDialog(): HTMLDialogElement {
  const dialog = document.createElement("dialog")
  dialog.id = ASSISTANT_DIALOG_ID
  dialog.setAttribute("aria-label", ASSISTANT_TITLE)

  const style = document.createElement("style")
  style.textContent = DIALOG_CSS

  const closeButton = document.createElement("button")
  closeButton.type = "button"
  closeButton.textContent = "Fermer"
  closeButton.addEventListener("click", () => dialog.close())

  const scroller = document.createElement("div")
  const content = document.createElement("div")
  content.append(closeButton, scroller)
  dialog.append(style, content)
  document.body.append(dialog)

  // Never runs: holds the settings of the assistant, and its place.
  const settings = document.createElement("script")
  settings.dataset.objet = ASSISTANT_FICHE
  settings.dataset.outil = "infotri"
  scroller.append(settings)
  const iframeId = `${ASSISTANT_DIALOG_ID}-iframe`
  const [attributes, extraAttributes] = getIframeAttributesAndExtra(
    settings,
    "dechet",
    { useAutoHeight: true, iframeId },
  )
  buildAndInsertIframeFrom(attributes, extraAttributes, settings, "assistant", {
    useIframeResizer: true,
    resizerOptions: {
      id: iframeId,
      // A new screen of the assistant: the dialog scrolls, not the host page.
      onScroll: () => {
        scroller.scrollTo(0, 0)
        return false
      },
    },
  })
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
