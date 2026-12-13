import { useCallback, useSyncExternalStore } from "react"

/** True while `query` matches (false where matchMedia is unavailable, e.g. old test DOMs). */
export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback(
    (onChange: () => void) => {
      if (typeof window.matchMedia !== "function") return () => {}
      const mql = window.matchMedia(query)
      mql.addEventListener?.("change", onChange)
      return () => mql.removeEventListener?.("change", onChange)
    },
    [query]
  )
  return useSyncExternalStore(
    subscribe,
    () => (typeof window.matchMedia === "function" ? window.matchMedia(query).matches : false),
    () => false
  )
}
