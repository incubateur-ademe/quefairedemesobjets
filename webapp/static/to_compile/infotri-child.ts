// Import @iframe-resizer/child to enable auto-resizing
// The script will quietly listen for messages from the parent page
import "@iframe-resizer/child"
import { INFOTRI_OUVRIR_ASSISTANT } from "./embed/helpers"

// `modale` comes from an embed script able to open the assistant in the host
// page; without it (bare <iframe>, older script) the link opens the site.
if (new URLSearchParams(window.location.search).has("modale")) {
  document
    .querySelector("[data-ouvre-assistant]")
    ?.addEventListener("click", (event) => {
      event.preventDefault()
      window.parent.postMessage({ type: INFOTRI_OUVRIR_ASSISTANT }, "*")
    })
}
