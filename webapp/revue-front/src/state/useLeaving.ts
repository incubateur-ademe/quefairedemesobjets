import { useEffect, useMemo, useRef, useState } from "react"

/** Elements leaving a list: each element of `ids` is `leaving` (shown fading out)
 * for `delay` ms, then `gone` (no longer shown), `onGone` being called just
 * before. An element no longer in `ids` (put back to validate, or reloaded out of
 * the list) is forgotten. */
export function useLeaving(ids: string[], delay: number, onGone: (id: string) => void) {
  const [goneIds, setGoneIds] = useState<ReadonlySet<string>>(() => new Set())
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>())
  const latest = useRef({ ids: new Set(ids), onGone })
  const signature = ids.join("\n")

  useEffect(() => {
    latest.current = { ids: new Set(ids), onGone }
  })

  useEffect(() => {
    const current = new Set(ids)
    for (const [id, timer] of timers.current) {
      if (!current.has(id)) {
        clearTimeout(timer)
        timers.current.delete(id)
      }
    }
    for (const id of current) {
      if (!timers.current.has(id)) {
        const timer = setTimeout(() => {
          latest.current.onGone(id)
          // Forgets the elements no longer leaving
          setGoneIds(
            (previous) =>
              new Set([...previous, id].filter((gone) => latest.current.ids.has(gone))),
          )
        }, delay)
        timers.current.set(id, timer)
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `ids` by value
  }, [signature, delay])

  useEffect(() => {
    const pending = timers.current
    return () => pending.forEach((timer) => clearTimeout(timer))
  }, [])

  return useMemo(
    () => ({
      leaving: new Set(ids.filter((id) => !goneIds.has(id))),
      gone: new Set(ids.filter((id) => goneIds.has(id))),
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `ids` by value
    [signature, goneIds],
  )
}
