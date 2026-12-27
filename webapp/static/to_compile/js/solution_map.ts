import { addOverlay, mapStyles, Overlay } from "carte-facile"
import "carte-facile/dist/carte-facile.css"
import {
  FitBoundsOptions,
  LngLat,
  LngLatBoundsLike,
  Map,
  Marker,
  NavigationControl,
  Popup,
  setWorkerUrl,
} from "maplibre-gl"
import "maplibre-gl/dist/maplibre-gl.css"
import maplibreWorkerSource from "bundle-text:maplibre-gl/dist/maplibre-gl-worker.mjs"
import MapController from "../controllers/carte/map_controller"
import { MAPLIBRE_LOCALE_FR } from "./maplibre_locale"
import type { Location } from "./types"

// maplibre-gl v6 resolves its worker from import.meta.url, which parcel does not
// preserve, so inline the bundled worker source as a blob URL instead.
setWorkerUrl(
  URL.createObjectURL(new Blob([maplibreWorkerSource], { type: "text/javascript" })),
)
const DEFAULT_LOCATION: LngLat = new LngLat(2.213749, 46.227638)
const DEFAULT_INITIAL_ZOOM: number = 5
const DEFAULT_MAX_ZOOM: number = 18

export class SolutionMap {
  map: Map
  #location: Location
  #mapWidthBeforeResize: number
  #controller: MapController
  #useOsm: boolean
  bboxValue?: Array<Number>
  points: Array<Array<Number>>
  #homePoint: Array<Number> | null = null
  mapPadding: number = 50
  initialZoom: number = DEFAULT_INITIAL_ZOOM

  constructor({
    selector,
    location,
    controller,
    initialZoom = DEFAULT_INITIAL_ZOOM,
    theme,
    locale,
  }: {
    selector: HTMLDivElement
    location: Location
    controller: MapController
    initialZoom: number
    theme: string
    locale?: Record<string, string>
  }) {
    this.#location = location
    this.#controller = controller

    // Use OSM tiles for Django admin, Carte Facile for public site
    this.#useOsm = theme === "osm"

    const osmStyle = {
      version: 8 as const,
      sources: {
        osm: {
          type: "raster" as const,
          tiles: [
            "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png",
            "https://b.tile.openstreetmap.org/{z}/{x}/{y}.png",
            "https://c.tile.openstreetmap.org/{z}/{x}/{y}.png",
          ],
          tileSize: 256,
        },
      },
      layers: [{ type: "raster" as const, id: "osm-layer", source: "osm" }],
    }

    this.map = new Map({
      container: selector,
      locale: { ...MAPLIBRE_LOCALE_FR, ...locale },
      style: this.#useOsm ? osmStyle : mapStyles.desaturated,
      zoom: initialZoom,
      maxZoom: this.#useOsm ? DEFAULT_MAX_ZOOM : 18.9,
      center: DEFAULT_LOCATION,
      attributionControl: {
        compact: true,
        ...(this.#useOsm && { customAttribution: "© OpenStreetMap contributors" }),
      },
    })

    if (!this.#useOsm) {
      addOverlay(this.map, Overlay.administrativeBoundaries)
    }
    // Add zoom controls
    this.#addZoomControl()

    if (
      this.#location.latitude !== undefined &&
      this.#location.longitude !== undefined
    ) {
      new Marker({
        element: this.#initialiseHomeMarker(selector),
      })
        .setLngLat([this.#location.longitude, this.#location.latitude])
        .setPopup(new Popup().setHTML("<p><strong>Vous êtes ici !</strong></p>"))
        .addTo(this.map)

      // Store home point for inclusion in fitBounds
      this.#homePoint = [this.#location.latitude, this.#location.longitude]
    }
  }

  #initialiseHomeMarker(container: HTMLElement) {
    const homePinPoint = container.querySelector<HTMLElement>(".home-icon")
    if (!homePinPoint) {
      return null
    }

    // The home pin point is hidden by default
    // so that it does not display randomly behind the preview screen.
    homePinPoint.classList.remove("qf-invisible")
    return homePinPoint
  }

  addActorMarkersToMap(actors: Array<HTMLElement>, bboxValue?: Array<Number>): void {
    const points: Array<Array<Number>> = []
    actors.forEach(function (actor: HTMLElement) {
      const longitude = actor.dataset?.longitude
      const latitude = actor.dataset?.latitude
      const draggable = actor.dataset?.draggable === "true"

      if (longitude && latitude) {
        let longitudeFloat = parseFloat(longitude.replace(",", "."))
        let latitudeFloat = parseFloat(latitude.replace(",", "."))
        actor.classList.remove("qf-invisible")

        const marker: Marker = new Marker({
          element: actor,
          draggable: draggable,
        }).setLngLat([longitudeFloat, latitudeFloat])

        if (draggable) {
          this.#setupMarkerDragListener(marker)
        }

        marker.addTo(this.map)
        points.push([latitudeFloat, longitudeFloat])
      }
    }, this)
    this.fitBounds(points, bboxValue)
  }

  #setupMarkerDragListener(marker: Marker) {
    marker.on("dragend", () => {
      const lngLat = marker.getLngLat()
      this.#controller.dispatch("markerDragged", {
        detail: {
          latitude: lngLat.lat.toString(),
          longitude: lngLat.lng.toString(),
          markerElement: marker.getElement(),
        },
        bubbles: true,
        cancelable: false,
      })
    })
  }

  fitBounds(points, bboxValue) {
    this.points = points
    this.bboxValue = bboxValue
    const fitBoundsOptions: FitBoundsOptions = {
      padding: this.mapPadding,
      duration: 0,
      ...(this.#useOsm && { maxZoom: DEFAULT_MAX_ZOOM - 1 }),
    }
    if (typeof bboxValue !== "undefined") {
      this.map.fitBounds(
        [
          [bboxValue.southWest.lng, bboxValue.southWest.lat],
          [bboxValue.northEast.lng, bboxValue.northEast.lat],
        ],
        fitBoundsOptions,
      )
    } else {
      // Include home point (user location) in bounds calculation
      const allPoints = this.#homePoint ? [...points, this.#homePoint] : points

      if (allPoints.length > 0) {
        // Compute bbox from points
        const lngs = allPoints.map((point) => point[1])
        const lats = allPoints.map((point) => point[0])
        const bounds: LngLatBoundsLike = [
          [Math.min(...lngs), Math.min(...lats)], // South-west
          [Math.max(...lngs), Math.max(...lats)], // North-east
        ]
        this.map.fitBounds(bounds, fitBoundsOptions)
      }
    }
  }

  #addZoomControl() {
    this.map.addControl(
      new NavigationControl({
        visualizePitch: false,
        visualizeRoll: false,
        showZoom: true,
        showCompass: false,
      }),
      "top-left",
    )
  }

  #dispatchMapChangedEvent(): void {
    const bounds = this.map.getBounds()
    const detail = {
      center: bounds.getCenter(),
      southWest: bounds.getSouthWest(),
      northEast: bounds.getNorthEast(),
    }
    const event = new CustomEvent("maplibre:mapChanged", {
      detail,
      bubbles: true,
    })
    this.#controller.mapChanged(event)
  }

  initEventListener(): void {
    // Map width is set here so that it can be compared during each resize.
    // If the map container grew, the value should be different, hence
    // considering the map to not be idle.
    // Once the mapWidth has stopped growing, we can consider the map as idle
    // and add events that will help set its boundaries and zoom level.
    this.#mapWidthBeforeResize = this.map.getContainer().offsetWidth
    const resizeObserver = new ResizeObserver(() => {
      this.map.resize()
      this.fitBounds(this.points, this.bboxValue)
      const currentMapWidth = this.map.getContainer().offsetWidth
      const resizeStopped =
        this.#mapWidthBeforeResize > 0 && this.#mapWidthBeforeResize === currentMapWidth
      if (resizeStopped) {
        // The 1s timeout here is arbitrary and prevents adding listener
        // when the map is still moving.
        setTimeout(() => {
          this.map.on("moveend", this.#dispatchMapChangedEvent.bind(this))
          resizeObserver.disconnect()
        }, 1000)
      }
      this.#mapWidthBeforeResize = currentMapWidth
    })
    resizeObserver.observe(this.map.getContainer())
  }
}
