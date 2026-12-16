import type { Stats, Vue } from "../../api/types"

/** Tuple of the lignes without champ (cluster: parent to delete), as sent to the
 * API (`revue.EMPTY_TUPLE`). */
export const EMPTY_TUPLE = "-"

export const tupleKey = (champs: string[]) =>
  champs.length ? champs.join(",") : EMPTY_TUPLE

export const tupleLabel = (champs: string[]) =>
  champs.length ? champs.join(" + ") : "aucun champ"

/** One chip per tuple of champs, multiple selection. */
export function TuplesBar({
  stats,
  vue,
  selected,
  onChange,
}: {
  stats: Stats | undefined
  vue: Vue
  selected: string[]
  onChange: (tuples: string[]) => void
}) {
  const toggle = (key: string) =>
    onChange(
      selected.includes(key)
        ? selected.filter((item) => item !== key)
        : [...selected, key],
    )
  return (
    <div className="tuplebar">
      <span
        className="tlabel"
        title={
          vue === "groupes"
            ? "nombre de groupes ayant au moins une ligne sur ce tuple"
            : "nombre de lignes par tuple"
        }
      >
        Tuples de champs
      </span>
      <div className="tuples">
        {stats?.tuples.map(({ champs, count }) => {
          const key = tupleKey(champs)
          return (
            <button
              key={key}
              type="button"
              className="chip"
              aria-pressed={selected.includes(key)}
              onClick={() => toggle(key)}
            >
              {tupleLabel(champs)}
              <span className="n">{count}</span>
            </button>
          )
        })}
      </div>
      {selected.length > 0 && (
        <button type="button" className="chip chip--ghost" onClick={() => onChange([])}>
          Tous
        </button>
      )}
    </div>
  )
}
