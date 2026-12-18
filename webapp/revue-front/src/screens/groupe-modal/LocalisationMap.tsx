import "maplibre-gl/dist/maplibre-gl.css"

import maplibreWorkerSource from "bundle-text:maplibre-gl/dist/maplibre-gl-worker.mjs"
import { LngLatBounds, Map, Marker, NavigationControl, setWorkerUrl } from "maplibre-gl"
import { useEffect, useRef } from "react"

import type { Point } from "../../api/types"

let workerReady = false

/** maplibre-gl v6 resolves its worker from import.meta.url, which Parcel does not
 * preserve: the bundled worker source is inlined as a blob URL (as in the webapp),
 * created with the first map. */
function setupWorker() {
  if (!workerReady) {
    setWorkerUrl(
      URL.createObjectURL(
        new Blob([maplibreWorkerSource], { type: "text/javascript" }),
      ),
    )
    workerReady = true
  }
}

/** Marker of the map: a point of the groupe, or the localisation of the
 * établissement in the Annuaire des entreprises. */
export type MarkerKey = Point["key"] | "AnnuaireEntreprises"
export type MarkerStyle = { color: string; text: string; label: string }
/** A point: a marker of MARKERS, or any key with its own `marker` (cluster). */
export type MapPoint = Omit<Point, "key"> &
  ({ key: MarkerKey; marker?: MarkerStyle } | { key: string; marker: MarkerStyle })

/** Markers of the localisation tab, as in the admin (suggestion-map-update). */
export const MARKERS: Record<MarkerKey, MarkerStyle> = {
  Origin: {
    color: "var(--mk-grey)",
    text: "",
    label: "Acteur initial avant l’application de la correction (acteur en base)",
  },
  Acteur: {
    color: "var(--mk-green)",
    text: "A",
    label: "Acteur importé après application de la modification",
  },
  RevisionActeur: {
    color: "var(--mk-blue)",
    text: "▶",
    label: "Correction après application de la modification",
  },
  ParentRevisionActeur: {
    color: "var(--mk-red)",
    text: "⏩",
    label: "Parent après application de la modification",
  },
  AnnuaireEntreprises: {
    color: "var(--mk-purple)",
    text: "AE",
    label: "Établissement dans l’Annuaire des entreprises",
  },
}

const OSM_STYLE = {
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
      attribution: "© OpenStreetMap contributors",
    },
  },
  layers: [{ type: "raster" as const, id: "osm", source: "osm" }],
}

function markerElement(point: MapPoint) {
  const style = point.marker ?? MARKERS[point.key as MarkerKey]
  const element = document.createElement("div")
  element.className = `pin${point.draggable ? " pin--drag" : ""}`
  element.dataset.markerKey = point.key
  element.title = style.label
  element.style.setProperty("--pin-color", style.color)
  element.innerHTML = `<span class="pin__head"><span class="pin__text"></span></span>`
  element.querySelector(".pin__text")!.textContent = style.text
  return element
}

/** Map with a marker per point. Releasing a draggable marker calls `onMove`;
 * clicking a marker calls `onFocus`; the `focused` marker is shown above the
 * others. The map is framed on the points when the fixed (not draggable) points
 * change, not when a marker is moved: it stays where the user left it. */
export function LocalisationMap({
  points,
  focused = null,
  onMove,
  onFocus,
}: {
  points: MapPoint[]
  focused?: string | null
  onMove: (key: string, latitude: number, longitude: number) => void
  onFocus?: (key: string) => void
}) {
  const container = useRef<HTMLDivElement>(null)
  const mapRef = useRef<Map | null>(null)
  const markers = useRef<Record<string, HTMLElement>>({})
  const callbacks = useRef({ onMove, onFocus })
  useEffect(() => {
    callbacks.current = { onMove, onFocus }
  })

  useEffect(() => {
    if (!container.current) {
      return
    }
    setupWorker()
    const map = new Map({
      container: container.current,
      style: OSM_STYLE,
      center: [2.2, 46.2],
      zoom: 5,
      maxZoom: 18,
      attributionControl: { compact: true },
    })
    map.addControl(new NavigationControl({ showCompass: false }))
    mapRef.current = map
    return () => {
      map.remove()
      mapRef.current = null
    }
  }, [])

  const signature = JSON.stringify(points)
  useEffect(() => {
    const map = mapRef.current
    if (!map) {
      return
    }
    markers.current = {}
    const added: Marker[] = []
    for (const point of points) {
      const element = markerElement(point)
      element.addEventListener("click", () => callbacks.current.onFocus?.(point.key))
      markers.current[point.key] = element
      const marker = new Marker({
        element,
        anchor: "bottom",
        draggable: point.draggable,
      })
        .setLngLat([point.longitude, point.latitude])
        .addTo(map)
      added.push(marker)
      if (point.draggable) {
        // Saved as soon as the marker is released, without confirmation
        marker.on("dragend", () => {
          const { lat, lng } = marker.getLngLat()
          callbacks.current.onMove(point.key, lat, lng)
        })
      }
    }
    return () => added.forEach((marker) => marker.remove())
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature])

  // Framing: on the fixed points only, so that moving a marker keeps the view
  const frame = JSON.stringify(points.filter((point) => !point.draggable))
  useEffect(() => {
    const map = mapRef.current
    if (!map || !points.length) {
      return
    }
    if (points.length === 1) {
      map.jumpTo({ center: [points[0].longitude, points[0].latitude], zoom: 15 })
      return
    }
    const bounds = new LngLatBounds()
    points.forEach((point) => bounds.extend([point.longitude, point.latitude]))
    map.fitBounds(bounds, { padding: 60, maxZoom: 17, duration: 0 })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [frame])

  // The focused marker goes above the others (markers overlap when the
  // positions are close)
  useEffect(() => {
    for (const [key, element] of Object.entries(markers.current)) {
      const isFocused = key === focused
      element.style.zIndex = isFocused ? "10" : ""
      element.classList.toggle("pin--focused", isFocused)
    }
  }, [focused, signature])

  return <div ref={container} className="mapbox" aria-label="Carte de localisation" />
}
