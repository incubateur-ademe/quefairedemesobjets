import { Application } from "@hotwired/stimulus"
import * as Turbo from "@hotwired/turbo"
import "./footnote_back"
import "./modal_escape"

import { registerLazyControllers } from "./lazy_controllers"

import AbTestController from "../controllers/shared/ab_test_controller"
import CopyController from "../controllers/shared/copy_controller"
import GenericAutocompleteController from "../controllers/shared/generic_autocomplete_controller"
import ScrollController from "../controllers/shared/scroll_controller"

import AddressAutocompleteController from "../controllers/carte/address_autocomplete_controller"
import CarteAddressAutocompleteController from "../controllers/carte/carte_address_autocomplete_controller"
import SearchSolutionFormController from "../controllers/carte/search_solution_form_controller"
import SsCatObjectAutocompleteController from "../controllers/formulaire/ss_cat_object_autocomplete_controller"
import ActeurDetailsController from "../controllers/carte/acteur_details"
import FrameLinkController from "../controllers/carte/frame_link_controller"
import TabsFocusController from "../controllers/carte/tabs_focus_controller"
import NextAutocompleteController from "../controllers/shared/next_autocomplete_controller"
import ResponsiveController from "../controllers/carte/responsive_controller"
import PinpointController from "../controllers/carte/pinpoint_controller"

// QFDMD
import SearchController from "../controllers/assistant/search"
import BlinkController from "../controllers/assistant/blink"
import StateController from "../controllers/assistant/state"

window.stimulus = Application.start()

// Eager: it must clear the frame src before Turbo loads it. PostHog stays lazy.
stimulus.register("ab-test", AbTestController)
stimulus.register("ss-cat-object-autocomplete", SsCatObjectAutocompleteController)
stimulus.register("address-autocomplete", AddressAutocompleteController)
stimulus.register("carte-address-autocomplete", CarteAddressAutocompleteController)
stimulus.register("search-solution-form", SearchSolutionFormController)
stimulus.register("autocomplete", GenericAutocompleteController)
stimulus.register("copy", CopyController)
stimulus.register("scroll", ScrollController)
stimulus.register("acteur-details", ActeurDetailsController)
stimulus.register("frame-link", FrameLinkController)
stimulus.register("tabs-focus", TabsFocusController)
stimulus.register("next-autocomplete", NextAutocompleteController)
stimulus.register("pinpoint", PinpointController)

stimulus.register("search", SearchController)
stimulus.register("blink", BlinkController)
stimulus.register("state", StateController)
stimulus.register("responsive", ResponsiveController)

// Loaded only on the pages that use them: they bring maplibre, PostHog and Sentry.
registerLazyControllers(stimulus, {
  analytics: () => import("../controllers/shared/analytics"),
  map: () => import("../controllers/carte/map_controller"),
})

Turbo.session.drive = false

document.addEventListener("DOMContentLoaded", () => {
  stimulus.debug = document.body.dataset.stimulusDebug
})
