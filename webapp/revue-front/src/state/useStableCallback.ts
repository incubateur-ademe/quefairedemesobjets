import { useCallback, useLayoutEffect, useRef } from "react"

/** A callback whose identity never changes but which always calls the latest
 * `callback`: lets the rows of a page be memoized on the handlers they receive. */
export function useStableCallback<Args extends unknown[], Result>(
  callback: (...args: Args) => Result,
): (...args: Args) => Result {
  const latest = useRef(callback)
  useLayoutEffect(() => {
    latest.current = callback
  })
  return useCallback((...args: Args) => latest.current(...args), [])
}
