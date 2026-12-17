import type { Groupe } from "../../api/types"
import { JsonEntries, JsonValue } from "../../components/common/JsonValue"

type Cluster = NonNullable<Groupe["cluster"]>

const formatValue = (value: unknown) =>
  value === null || value === undefined
    ? ""
    : typeof value === "object"
      ? JSON.stringify(value)
      : String(value)

const formatDistance = (distance: number) => `${distance} m`

/** One line summing up a cluster: identifier, exact match, fuzzy fields,
 * distance. */
export function clusterSummary(cluster: Cluster): string {
  const exact = Object.entries(cluster.exact_match)
    .map(([champ, value]) => `${champ} = ${formatValue(value)}`)
    .join(", ")
  return [
    cluster.cluster_id && `cluster ${cluster.cluster_id}`,
    exact && `🎯 ${exact}`,
    cluster.champs_fuzzy.length > 0 && `〰️ ${cluster.champs_fuzzy.join(", ")}`,
    cluster.distance && `📏 ${formatDistance(cluster.distance)}`,
  ]
    .filter(Boolean)
    .join(" · ")
}

const isEmpty = (value: unknown) =>
  value === null ||
  value === undefined ||
  (typeof value === "object" && Object.keys(value as object).length === 0)

/** Label and value on one line */
function InlineItem({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="cluster__inline">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  )
}

/** Context of a cluster in the header of its groupe: a truncated line, expanded
 * to the details written by the DAG, the stats last. */
export function ClusterSummary({ cluster }: { cluster: Cluster }) {
  const summary = clusterSummary(cluster)
  return (
    <details className="cluster" onClick={(event) => event.stopPropagation()}>
      <summary title={summary}>
        <span className="cluster__line">{summary || "Cluster"}</span>
      </summary>
      <div className="cluster__details">
        <dl>
          {cluster.cluster_id && (
            <InlineItem label="Cluster">
              <span className="mono">{cluster.cluster_id}</span>
            </InlineItem>
          )}
          {cluster.champs_exact.length > 0 && (
            <InlineItem label="🎯 Champs exacts">
              {cluster.champs_exact.join(", ")}
            </InlineItem>
          )}
          {cluster.champs_fuzzy.length > 0 && (
            <InlineItem label="〰️ Champs fuzzy">
              {cluster.champs_fuzzy.join(", ")}
            </InlineItem>
          )}
          {cluster.distance ? (
            <InlineItem label="📏 Distance">
              {formatDistance(cluster.distance)}
            </InlineItem>
          ) : null}
          {Object.keys(cluster.exact_match).length > 0 && (
            <>
              <dt>🎯 Correspondance exacte</dt>
              <dd>
                <JsonEntries entries={Object.entries(cluster.exact_match)} />
              </dd>
            </>
          )}
          {!isEmpty(cluster.metadata) && (
            <>
              <dt>📊 Statistiques du cluster</dt>
              <dd>
                <JsonValue value={cluster.metadata} />
              </dd>
            </>
          )}
        </dl>
      </div>
    </details>
  )
}
