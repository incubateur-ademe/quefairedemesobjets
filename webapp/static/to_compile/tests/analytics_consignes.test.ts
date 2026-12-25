import "@testing-library/jest-dom"
import { Application } from "@hotwired/stimulus"
import AnalyticsController from "../controllers/shared/analytics"

const capture = jest.fn()

jest.mock("posthog-js", () => ({
  __esModule: true,
  default: {
    init: jest.fn(),
    identify: jest.fn(),
    register: jest.fn(),
    debug: jest.fn(),
    capture: (...args: unknown[]) => capture(...args),
  },
}))

jest.mock("../js/sentry", () => ({ initSentry: jest.fn() }))

type ObserverCallback = (entries: Partial<IntersectionObserverEntry>[]) => void

let observerCallback: ObserverCallback
const observed: Element[] = []

class FakeIntersectionObserver {
  constructor(callback: ObserverCallback) {
    observerCallback = callback
  }
  observe(element: Element) {
    observed.push(element)
  }
  unobserve() {}
  disconnect() {}
}

function entry(target: Element, isIntersecting: boolean, bottom: number) {
  return {
    target,
    isIntersecting,
    boundingClientRect: { bottom } as DOMRectReadOnly,
  }
}

async function setupPage(grids: number[]) {
  document.body.innerHTML = `
    <div data-controller="analytics"
         data-analytics-initial-action-value="produitPageView">
      ${grids
        .map(
          (count) =>
            `<div data-analytics-target="consignes" data-consignes-count="${count}"></div>`,
        )
        .join("")}
    </div>`
  const application = Application.start()
  application.register("analytics", AnalyticsController)
  await new Promise((resolve) => setTimeout(resolve, 0))
  return Array.from(document.querySelectorAll("[data-analytics-target]"))
}

function capturedEvents() {
  return capture.mock.calls.map(([event]) => event).filter((e) => e !== "$set")
}

function conversionScore() {
  const sets = capture.mock.calls.filter(([event]) => event === "$set")
  return sets[sets.length - 1]?.[1].$set.conversionScore
}

describe("Analytics: lecture des consignes", () => {
  beforeEach(() => {
    capture.mockReset()
    observed.length = 0
    sessionStorage.clear()
    window.IntersectionObserver =
      FakeIntersectionObserver as unknown as typeof IntersectionObserver
  })

  it("observes every grid of the page", async () => {
    const grids = await setupPage([3, 2])
    expect(observed).toEqual(grids)
  })

  it("a produit page view no longer scores", async () => {
    await setupPage([3])
    expect(conversionScore()).toBe(0)
  })

  it("captures consignes_viewed once, when a grid enters the viewport", async () => {
    const [first, second] = await setupPage([3, 2])
    observerCallback([entry(first, true, 500), entry(second, false, 900)])
    observerCallback([entry(second, true, 700)])

    expect(capturedEvents()).toEqual(["consignes_viewed"])
    expect(capture).toHaveBeenCalledWith("consignes_viewed", {
      grilles: 2,
      consignes: 5,
    })
  })

  it("captures consignes_read and scores when the last grid leaves through the top", async () => {
    const [first, second] = await setupPage([3, 2])
    observerCallback([entry(first, true, 500), entry(second, false, 900)])
    observerCallback([entry(second, false, -10)])
    observerCallback([entry(second, false, -20)])
    await new Promise((resolve) => setTimeout(resolve, 0))

    expect(capturedEvents()).toEqual(["consignes_viewed", "consignes_read"])
    expect(conversionScore()).toBe(1)
  })

  it("shows the score in the debug banner", async () => {
    const [grid] = await setupPage([3])
    document.body.insertAdjacentHTML(
      "afterbegin",
      '<span id="posthog-banner-conversion-score"></span>',
    )
    observerCallback([entry(grid, true, 500)])
    observerCallback([entry(grid, false, -10)])
    await new Promise((resolve) => setTimeout(resolve, 0))

    expect(
      document.getElementById("posthog-banner-conversion-score"),
    ).toHaveTextContent("1")
  })

  it("does not count a grid left through the bottom", async () => {
    const [grid] = await setupPage([3])
    observerCallback([entry(grid, true, 500)])
    observerCallback([entry(grid, false, 1200)])

    expect(capturedEvents()).toEqual(["consignes_viewed"])
  })

  it("does not count the first grid leaving when another follows", async () => {
    const [first] = await setupPage([3, 2])
    observerCallback([entry(first, true, 500)])
    observerCallback([entry(first, false, -10)])

    expect(capturedEvents()).toEqual(["consignes_viewed"])
  })

  it("does not count consignes never seen", async () => {
    const [grid] = await setupPage([3])
    observerCallback([entry(grid, false, -10)])

    expect(capturedEvents()).toEqual([])
  })
})
