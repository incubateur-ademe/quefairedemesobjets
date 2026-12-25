import { useState } from "react"

import type { GroupeActions } from "../../api/mutations"
import type { GroupeDetail } from "../../api/types"
import { LocalisationMap, type MapPoint, type MarkerStyle } from "./LocalisationMap"

type ClusterPoint = NonNullable<GroupeDetail["localisation"]["cluster_points"]>[number]
type Kind = ClusterPoint["kind"]

/** Markers of the map of a cluster, as in the admin. */
export const CLUSTER_MARKERS: Record<Kind, MarkerStyle> = {
  parent: {
    color: "var(--mk-blue)",
    text: "P",
    label: "Parent après application (déplaçable)",
  },
  parent_actuel: {
    color: "var(--mk-blue)",
    text: "",
    label: "Parent actuel, si sa localisation change",
  },
  rattache: {
    color: "var(--mk-green)",
    text: "",
    label: "Acteur à rattacher au parent",
  },
  enfant: {
    color: "var(--mk-grey)",
    text: "",
    label: "Acteur déjà enfant du parent",
  },
  supprime: {
    color: "var(--mk-red)",
    text: "",
    label: "Parent à supprimer",
  },
}

const LATLONG = ["latitude", "longitude"]

/** Map of a cluster: its acteurs by role. Releasing the parent saves its
 * localisation on its (latitude, longitude) ligne, created when needed. */
export function ClusterLocalisationTab({
  groupe,
  actions,
}: {
  groupe: GroupeDetail
  actions: GroupeActions
}) {
  const clusterPoints = groupe.localisation.cluster_points ?? []
  const [focused, setFocused] = useState<string | null>(null)
  const parentId = groupe.cluster?.parent_id ?? groupe.acteur.identifiant_unique
  const ligne = {
    key: groupe.localisation.ligne ?? `${groupe.id}:${parentId}:${LATLONG.join(",")}`,
    champs: LATLONG,
  }
  const points: MapPoint[] = clusterPoints.map((point) => ({
    key: `${point.kind}:${point.identifiant_unique}`,
    latitude: point.latitude,
    longitude: point.longitude,
    draggable: point.draggable,
    marker: {
      ...CLUSTER_MARKERS[point.kind],
      label: `${CLUSTER_MARKERS[point.kind].label} : ${point.nom || point.identifiant_unique}`,
    },
  }))
  const kinds = (Object.keys(CLUSTER_MARKERS) as Kind[]).filter((kind) =>
    clusterPoints.some((point) => point.kind === kind),
  )
  if (!points.length) {
    return <p className="hint">Aucun acteur du cluster n’est localisé.</p>
  }
  return (
    <div className="localisation">
      <LocalisationMap
        key={groupe.id}
        points={points}
        focused={focused}
        onFocus={setFocused}
        onMove={(_, latitude, longitude) => {
          actions
            .upsertProposition(groupe, ligne, "ParentRevisionActeur", {
              latitude: latitude.toFixed(6),
              longitude: longitude.toFixed(6),
            })
            .catch(() => {})
        }}
      />
      <div className="legend-map">
        <h3>Légende</h3>
        {kinds.map((kind) => {
          const acteurs = clusterPoints.filter((point) => point.kind === kind)
          return (
            <div key={kind} className="legend-map__item">
              <span
                className="pin pin--legend"
                style={
                  { "--pin-color": CLUSTER_MARKERS[kind].color } as React.CSSProperties
                }
              >
                <span className="pin__head">
                  <span className="pin__text">{CLUSTER_MARKERS[kind].text}</span>
                </span>
              </span>
              <div>
                <div>{CLUSTER_MARKERS[kind].label}</div>
                <ul className="legend-map__acteurs">
                  {acteurs.map((point) => {
                    const key = `${point.kind}:${point.identifiant_unique}`
                    return (
                      <li key={key}>
                        <button
                          type="button"
                          className="lk"
                          title="Afficher ce marqueur au-dessus des autres"
                          aria-pressed={focused === key}
                          onClick={() => setFocused(key)}
                        >
                          {point.nom || point.identifiant_unique}
                        </button>{" "}
                        <span className="mono muted">{point.identifiant_unique}</span>
                        {(point.kind === "parent" ||
                          point.kind === "parent_actuel") && (
                          <span className="mono muted">
                            {" "}
                            · {point.latitude.toFixed(6)}, {point.longitude.toFixed(6)}
                          </span>
                        )}
                        {point.draggable && <span className="hint"> · déplaçable</span>}
                      </li>
                    )
                  })}
                </ul>
              </div>
            </div>
          )
        })}
        <p className="hint">
          Relâcher le parent enregistre aussitôt sa position sur la ligne (latitude,
          longitude) du parent ; la ligne reste à valider.
        </p>
      </div>
    </div>
  )
}
