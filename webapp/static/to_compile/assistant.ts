import "./styles/assistant.css"

// Child half of iframe-resizer: the host page's iframe.js runs the parent half.
import "@iframe-resizer/child"
import posthog from "posthog-js"

import "./js/assistant/application"

// iframe-resizer observes the <body> found at startup, but Turbo Drive swaps
// the body on every visit: observe the current one instead.
const bodyObserver = new ResizeObserver(() => window.parentIFrame?.resize())
let isFirstLoad = true

document.addEventListener("turbo:load", () => {
  bodyObserver.disconnect()
  bodyObserver.observe(document.body)
  if (!isFirstLoad) {
    window.parentIFrame?.scrollToOffset(0, 0)
    // PostHog only captures the pageview of the initial load.
    posthog.capture("$pageview")
  }
  isFirstLoad = false
  dispatchActeurViewed()
})

// The analytics controller turns this event into `acteur_viewed`, as on the carte.
function dispatchActeurViewed() {
  const lieu = document.querySelector<HTMLElement>("article[data-acteur-uuid]")
  if (!lieu) return
  document.documentElement.dispatchEvent(
    new CustomEvent("acteur-details:viewed", {
      detail: {
        acteurUuid: lieu.dataset.acteurUuid,
        acteurType: lieu.dataset.acteurType,
        sources: lieu.dataset.acteurSources?.split(",").filter(Boolean) ?? [],
      },
    }),
  )
}
