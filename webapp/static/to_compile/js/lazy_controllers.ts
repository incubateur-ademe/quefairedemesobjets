import type { Application, ControllerConstructor } from "@hotwired/stimulus"

type ControllerLoader = () => Promise<{ default: ControllerConstructor }>

/**
 * Registers Stimulus controllers whose code is only downloaded once an element
 * using them is in the page, so that heavy dependencies (maplibre, PostHog,
 * Sentry) stay out of the main bundle.
 *
 * Stimulus connects the elements already in the page when the controller is
 * registered, so the markup does not change.
 */
export function registerLazyControllers(
  application: Application,
  loaders: Record<string, ControllerLoader>,
) {
  const pending = new Map(Object.entries(loaders))

  const loadUsedControllers = () => {
    for (const [identifier, loader] of pending) {
      if (!document.querySelector(`[data-controller~="${identifier}"]`)) continue
      pending.delete(identifier)
      loader().then(
        (module) => application.register(identifier, module.default),
        (error) =>
          console.error(`Could not load the "${identifier}" controller`, error),
      )
    }
    if (pending.size === 0) observer.disconnect()
  }

  const observer = new MutationObserver(loadUsedControllers)
  observer.observe(document.documentElement, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["data-controller"],
  })
  // Not synchronously: Parcel fills in its table of chunk file names after the
  // entry module has run, so an import() started now would request the chunk
  // by its internal id (e.g. /static/8Ef4c) and get a 404.
  queueMicrotask(loadUsedControllers)
}
