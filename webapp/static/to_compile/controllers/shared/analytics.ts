import { Controller } from "@hotwired/stimulus"
import { InteractionType as PosthogUIInteractionType } from "../../js/types"
import posthog, { PostHogConfig } from "posthog-js"
import { clearSearchTermCookie, setSearchTermCookie } from "../../js/helpers"
import { initSentry } from "../../js/sentry"

const IFRAME_REFERRER_SESSION_KEY = "qf_ifr"
const CONSENT_DURATION_IN_DAYS = 183
const CONSENT_SERVICE = "posthogqf"
// Tools that open the assistant themselves name themselves in its URL.
const OUTILS_FROM_URL = ["infotri"]

type PersonProperties = {
  iframe: boolean
  iframeReferrer?: string
  iframeFromScript?: boolean
}

type UserConversionConfig = {
  homePageView: number
  produitPageView: number
  contentPageWithConversionView: number
  userInteractionWithMap: number
  userInteractionWithSolutionDetails: number
}

export default class extends Controller<HTMLElement> {
  /**
  A Posthog user has some custom values that we set
  - The user informations : email, username, admin (or not)
  - If the page loads in an iframe
  - The conversion score : if a user executes a specific set of actions, we consider
    it as converted. For example : see a Produit page, interact with the map, etc...
  */
  declare readonly initialActionValue
  declare readonly posthogDebugValue
  declare readonly posthogKeyValue
  declare readonly sentryDsnValue
  declare readonly sentryEnvironmentValue
  declare readonly userAdminValue
  declare readonly userEmailValue
  declare readonly userUsernameValue
  declare userConversionScoreValue

  personProperties: PersonProperties = {
    iframe: false,
  }

  #iframePageViewedFired = false
  #iframeInteractedFired = false

  static values = {
    initialAction: String,
    posthogDebug: Boolean,
    posthogKey: String,
    sentryDsn: String,
    sentryEnvironment: String,
    userAdmin: Boolean,
    userConversionScore: Object,
    userEmail: String,
    userUsername: String,
  }

  posthogConfig: Partial<PostHogConfig> = {
    api_host: "/ph",
    ui_host: "https://eu.posthog.com",
    autocapture: false,
    capture_pageview: true,
    capture_pageleave: true,
    person_profiles: "always",
    persistence: "localStorage+cookie",
    cookie_expiration: CONSENT_DURATION_IN_DAYS,
    // Until the visitor accepts, events are sent without any storage on the device.
    cookieless_mode: "on_reject",
    opt_out_capturing_by_default: true,
  }

  // The user conversion score is computed from several actions : page views,
  // clicks on specific UI areas, etc.
  //
  // Each action has it own score, for example a specific action
  // might score 2 points because of its importance.
  //
  // Each action is listed in the object below with the format :
  // { action name : points added when action is triggered }
  userConversionScoreConfig: UserConversionConfig = {
    homePageView: 0,
    produitPageView: 1,
    contentPageWithConversionView: 1,
    userInteractionWithMap: 1,
    userInteractionWithSolutionDetails: 1,
  }

  initialize(): void {
    initSentry(this.sentryDsnValue, this.sentryEnvironmentValue)
    // No consent banner inside an iframe: nothing is ever stored there.
    posthog.init(this.posthogKeyValue, {
      ...this.posthogConfig,
      cookieless_mode: this.#areWeInAnIframe() ? "always" : "on_reject",
    })
    this.#initialiseIframeRelatedPersonProperties()
    this.#setupConsent()
    this.#identifyAuthenticatedUser()
    this.#registerSuperProperties()
    this.#syncSessionStorageWithLocalConversionScore()
    this.#setupIframeTracking()
    this.#computeConversionScoreFromSessionStorage()
    this.#setInitialActionValue()

    posthog.debug(!!this.posthogDebugValue)
    this.#setupAutocompleteResultClickListener()
    this.#setupActeurViewedListener()
    this.#setupViewModeToggleListener()
  }

  // Capture when the user flips the carte/liste segmented control.
  // Used as a counter-metric for the produit-carte-default-view-mobile experiment:
  // identifies users who flipped away from the variant they were assigned.
  #setupViewModeToggleListener() {
    document.addEventListener(
      "submit",
      (e: Event) => {
        const form = e.target
        if (!(form instanceof HTMLFormElement)) return
        const formData = new FormData(form)
        const fromViewMode = formData.get("view_mode-view")
        if (fromViewMode === null) return
        posthog.capture("carte_view_mode_toggled", {
          to: String(fromViewMode),
        })
      },
      true,
    )
  }

  #setupActeurViewedListener() {
    this.element.addEventListener("acteur-details:viewed", (e: Event) => {
      const { acteurUuid, acteurType, sources } = (e as CustomEvent).detail
      this.capture("acteur_viewed", {
        acteurUuid,
        acteurType,
        sources,
        searchAddress: localStorage.getItem("adresse") ?? undefined,
        searchLatitude: localStorage.getItem("latitude") ?? undefined,
        searchLongitude: localStorage.getItem("longitude") ?? undefined,
      })
    })
  }

  userConversionScoreValueChanged(value) {
    this.#captureUserConversionScore()
    this.#syncSessionStorageWithLocalConversionScore()
  }

  // An initial action can be set in the template, as a Stimulus Value.
  // This value is read when initializing the controller, and set the default score.
  // For example, viewing the homepage or a Produit page scores 1 point.
  #setInitialActionValue() {
    if (
      this.initialActionValue &&
      !(this.initialActionValue in this.userConversionScoreConfig)
    ) {
      console.log(`${this.initialActionValue} is not a valid action value`)
      return
    }

    this.userConversionScoreValue = {
      ...this.userConversionScoreValue,
      [this.initialActionValue]:
        this.userConversionScoreConfig[this.initialActionValue],
    }
  }

  #syncSessionStorageWithLocalConversionScore() {
    for (const key of Object.keys(this.userConversionScoreConfig)) {
      if (key in this.userConversionScoreValue) {
        sessionStorage.setItem(key, this.userConversionScoreValue[key])
      }
    }
  }

  // The consent banner (tarteaucitron) stores the visitor's choice in its own
  // cookie and dispatches an event on document each time the choice changes.
  #setupConsent() {
    if (this.personProperties.iframe) return
    const hasConsent = () => document.cookie.includes(`${CONSENT_SERVICE}=true`)
    const applyConsent = (isGranted: boolean) => {
      const wasGranted = posthog.get_explicit_consent_status() === "granted"
      if (isGranted === wasGranted) return
      // Both calls reset the PostHog instance, which drops what was registered.
      if (isGranted) {
        posthog.opt_in_capturing({ captureEventName: false })
      } else {
        posthog.opt_out_capturing()
      }
      this.#identifyAuthenticatedUser()
      this.#registerSuperProperties()
    }
    applyConsent(hasConsent())
    document.addEventListener(`${CONSENT_SERVICE}_allowed`, () => applyConsent(true))
    document.addEventListener(`${CONSENT_SERVICE}_disallowed`, () =>
      applyConsent(false),
    )
  }

  // This is used to discriminate authenticated users (LVAO Team)
  // from anonymous users.
  // In PostHog, authenticated users are excluded from insights.
  #identifyAuthenticatedUser() {
    if (this.userUsernameValue) {
      posthog.identify(this.userUsernameValue, {
        email: this.userEmailValue,
        admin: this.userAdminValue,
      })
    }
  }

  #registerSuperProperties() {
    const { pageType, pageSlug } = this.#iframePageProperties()
    posthog.register({
      isIframe: this.personProperties.iframe,
      outil: this.#outilFromUrl() ?? pageType,
      pageSlug,
      ref: this.personProperties.iframeReferrer ?? null,
      // identify() has no effect without consent: this flags the team's events.
      internal: !!this.userUsernameValue,
    })
  }

  #outilFromUrl(): string | null {
    const outil = new URLSearchParams(window.location.search).get("outil")
    return outil && OUTILS_FROM_URL.includes(outil) ? outil : null
  }

  // The iframe URL parameter is not always set :
  // - After a navigation (click on a link)
  // - If the iframe integration does not use our script
  // In all these cases, we still want to determine
  // whether the user browse inside an iframe or not.
  #initialiseIframeRelatedPersonProperties() {
    const weAreInAnIframe = this.#areWeInAnIframe()
    this.personProperties.iframe = weAreInAnIframe

    const referrer = this.#fetchReferrer(weAreInAnIframe)
    if (referrer) {
      this.personProperties.iframeReferrer = referrer
    }

    const url = new URL(window.location.href)
    // Every embed script adds `ref`; a bare <iframe> has none.
    this.personProperties.iframeFromScript = url.searchParams.has("ref")
  }

  #areWeInAnIframe(): boolean {
    let weAreInAnIframe = false

    try {
      if (window.self !== window.top) {
        weAreInAnIframe = true
      }
    } catch (e) {
      // Unable to access window.top
      // this might be due to cross-origin restrictions.
      // Assuming it's inside an iframe.
      weAreInAnIframe = true
    }

    return weAreInAnIframe
  }

  #fetchReferrer(weAreInAnIframe: boolean): string | undefined {
    let referrer

    // First, try to get the stored referrer from sessionStorage
    // This ensures we don't lose it on subsequent navigations
    const storedReferrer = sessionStorage.getItem(IFRAME_REFERRER_SESSION_KEY)
    if (storedReferrer) {
      referrer = storedReferrer
    }

    // Check if the referrer was passed via URL parameter from the iframe script
    // This is the most reliable method as it captures the full parent URL including query params
    const url = new URL(window.location.href)
    const encodedReferrer = url.searchParams.get("ref")
    if (encodedReferrer) {
      try {
        const decodedReferrer = atob(encodedReferrer)
        referrer = decodedReferrer
      } catch (e) {
        console.warn("Unable to decode referrer from URL parameter:", e)
      }
    }

    // For same-origin iframes, we can access the parent URL directly
    try {
      if (window.self !== window.top) {
        referrer = window.top?.location.href
      }
    } catch (e) {
      // Unable to access window.top due to cross-origin restrictions
    }

    // For cross-origin iframes, document.referrer contains the parent URL
    // But only on the first load - so we need to persist it
    if (document.referrer && !document.referrer.includes(document.location.origin)) {
      // Only set referrer if we don't already have one
      // This prevents overwriting the original referrer on subsequent navigations
      if (!referrer) {
        referrer = document.referrer
      }
    }

    // Persist the referrer in sessionStorage so it survives navigations
    // Only store if we have a referrer and are in an iframe
    if (weAreInAnIframe && referrer && !storedReferrer) {
      try {
        sessionStorage.setItem(IFRAME_REFERRER_SESSION_KEY, referrer)
      } catch (e) {
        // SessionStorage might not be available (privacy mode, etc.)
        console.warn("Unable to persist iframe referrer:", e)
      }
    }

    return referrer
  }

  #computeConversionScoreFromSessionStorage() {
    let conversionScore = {}
    for (const key of Object.keys(this.userConversionScoreConfig)) {
      if (sessionStorage.getItem(key)) {
        conversionScore[key] = parseInt(sessionStorage.getItem(key)!)
      }
    }

    this.userConversionScoreValue = {
      ...this.userConversionScoreValue,
      ...conversionScore,
    }
  }

  #updateDebugInspectorUI() {
    const posthogBannerConversionScore = document.querySelector(
      "#posthog-banner-conversion-score",
    )
    if (posthogBannerConversionScore) {
      posthogBannerConversionScore.textContent =
        this.userConversionScoreValue.toString()
    }
  }

  async #captureUserConversionScore() {
    posthog.capture("$set", {
      $set: {
        ...this.personProperties,
        conversionScore: this.#computeConversionScoreFromActions(),
        conversionActions: this.userConversionScoreValue,
      },
    })
    this.#updateDebugInspectorUI()
  }

  #setupAutocompleteResultClickListener() {
    this.element.addEventListener("next-autocomplete:result-click", (e: Event) => {
      const {
        eventName,
        fieldName,
        position,
        inputText,
        searchTermId,
        searchTermName,
      } = (e as CustomEvent).detail
      if (!eventName) return
      posthog.capture(eventName, {
        fieldName,
        position,
        inputText,
        searchTermId,
        searchTermName,
      })
      if (searchTermId) {
        setSearchTermCookie(searchTermId)
      } else {
        clearSearchTermCookie()
      }
    })
  }
  capture(event: string, properties?: Record<string, unknown>) {
    posthog.capture(event, properties)
  }

  #computeConversionScoreFromActions() {
    let score = 0
    for (const value of Object.values(this.userConversionScoreValue)) {
      // TODO: type
      score += value as number
    }
    return score
  }

  #setupIframeTracking() {
    if (!this.personProperties.iframe) return
    this.#setupViewportTracking()
    this.#setupInteractionTracking()
    this.#setupUtmLinks()
  }

  #setupUtmLinks() {
    const decorate = (a: HTMLAnchorElement) => {
      try {
        const url = new URL(a.href, window.location.href)
        if (url.hostname !== window.location.hostname) return
        if (url.searchParams.has("utm_source")) return
        url.searchParams.set("utm_source", "qfdmod")
        a.href = url.toString()
      } catch {
        // malformed href — skip
      }
    }

    document.querySelectorAll<HTMLAnchorElement>("a[href]").forEach(decorate)

    new MutationObserver((mutations) => {
      for (const mutation of mutations) {
        for (const node of mutation.addedNodes) {
          if (node instanceof HTMLAnchorElement) {
            decorate(node)
          } else if (node instanceof Element) {
            node.querySelectorAll<HTMLAnchorElement>("a[href]").forEach(decorate)
          }
        }
      }
    }).observe(document.body, { childList: true, subtree: true })
  }

  #iframePageProperties(): { pageType: string; pageSlug: string } {
    const pathname = window.location.pathname
    const carteSlugMatch = pathname.match(/^\/carte\/(.+)$/)
    if (carteSlugMatch) {
      return { pageType: "carte_sur_mesure", pageSlug: carteSlugMatch[1] }
    }
    if (pathname === "/carte" || pathname === "/carte/") {
      return { pageType: "carte", pageSlug: "" }
    }
    if (pathname.startsWith("/formulaire")) {
      return { pageType: "formulaire", pageSlug: "" }
    }
    if (pathname.startsWith("/infotri")) {
      return { pageType: "infotri", pageSlug: "" }
    }
    return { pageType: "quefaire", pageSlug: pathname.replace(/^\//, "") }
  }

  // Fires iframe_page_viewed once when the parent page signals that this
  // iframe has entered the viewport (via postMessage from iframe_functions.ts).
  #setupViewportTracking() {
    window.addEventListener("message", (event: MessageEvent) => {
      if (this.#iframePageViewedFired) return
      // Only accept messages from our direct parent frame.
      // This prevents arbitrary third-party scripts on the embedding page
      // from spoofing the iframe_in_viewport signal.
      if (event.source !== window.parent) return
      if (!event.data || event.data.type !== "iframe_in_viewport") return
      this.#iframePageViewedFired = true
      this.capture("iframe_page_viewed", this.#iframePageProperties())
    })
  }

  // Fires interacted_with_iframe once on first mouse or touch interaction
  // inside the iframe body.
  #setupInteractionTracking() {
    const fireOnce = () => {
      if (this.#iframeInteractedFired) return
      this.#iframeInteractedFired = true
      this.capture("interacted_with_iframe", this.#iframePageProperties())
    }
    document.body.addEventListener("mouseover", fireOnce, { once: true })
    document.body.addEventListener("touchstart", fireOnce, { once: true })
  }

  #captureUIInteraction(
    userConversionKey: keyof UserConversionConfig,
    UIInteractionType: PosthogUIInteractionType,
  ) {
    const currentValue = this.userConversionScoreValue[userConversionKey] || 0
    this.userConversionScoreValue = {
      ...this.userConversionScoreValue,
      [userConversionKey]:
        currentValue + this.userConversionScoreConfig[userConversionKey],
    }
  }

  captureInteractionWithSolutionDetails() {
    this.#captureUIInteraction("userInteractionWithSolutionDetails", "solution_details")
  }

  captureInteractionWithMap() {
    this.#captureUIInteraction("userInteractionWithMap", "map")
  }
}
