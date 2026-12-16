import type { Groupe } from "../../api/types"
import { JsonEntries, JsonValue } from "../../components/common/JsonValue"

type Cluster = NonNullable<Groupe["cluster"]>

const formatValue = (value: unknown) =>
  value === null || value === undefined
    ? ""
    : typeof value === "object"
      ? JSON.stringify(value)
      : String(value)

/** One line summing up a cluster: identifier, exact match, fuzzy fields. */
export function clusterSummary(cluster: Cluster): string {
  const exact = Object.entries(cluster.exact_match)
    .map(([champ, value]) => `${champ} = ${formatValue(value)}`)
    .join(", ")
  return [
    cluster.cluster_id && `cluster ${cluster.cluster_id}`,
    exact && `🎯 ${exact}`,
    cluster.champs_fuzzy.length > 0 && `〰️ ${cluster.champs_fuzzy.join(", ")}`,
  ]
    .filter(Boolean)
    .join(" · ")
}

const isEmpty = (value: unknown) =>
  value === null ||
  value === undefined ||
  (typeof value === "object" && Object.keys(value as object).length === 0)

/** Context of a cluster in the header of its groupe: a truncated line, expanded
 * to the details written by the DAG (as the header of the admin). */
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
            <>
              <dt>Cluster</dt>
              <dd className="mono">{cluster.cluster_id}</dd>
            </>
          )}
          {cluster.parent_id && (
            <>
              <dt>Parent</dt>
              <dd className="mono">{cluster.parent_id}</dd>
            </>
          )}
          {Object.keys(cluster.exact_match).length > 0 && (
            <>
              <dt>🎯 Correspondance exacte</dt>
              <dd>
                <JsonEntries entries={Object.entries(cluster.exact_match)} />
              </dd>
            </>
          )}
          {cluster.champs_exact.length > 0 && (
            <>
              <dt>Champs exacts</dt>
              <dd>{cluster.champs_exact.join(", ")}</dd>
            </>
          )}
          {cluster.champs_fuzzy.length > 0 && (
            <>
              <dt>〰️ Champs fuzzy</dt>
              <dd>{cluster.champs_fuzzy.join(", ")}</dd>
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
          {!isEmpty(cluster.fuzzy_details) && (
            <>
              <dt>Détails fuzzy</dt>
              <dd>
                <JsonValue value={cluster.fuzzy_details} />
              </dd>
            </>
          )}
        </dl>
        <p className="hint">
          Pour sortir un acteur du cluster, le détacher (vider son parent_id).
        </p>
      </div>
    </details>
  )
}
