/**
 * Unsaved-changes guard (T-58). In-app navigation away from an editor with unsaved changes
 * opens the app's ConfirmDialog; closing or reloading the tab keeps the browser's native
 * beforeunload prompt (browsers do not allow a custom dialog there).
 *
 * `when` is the single switch: today editors pass their dirty flag. With autosave (T-55) an
 * editor passes "a save is pending or failed" instead, so the guard and autosave never fight.
 * Needs a data router (App uses createBrowserRouter) for useBlocker.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react"
import { useBlocker } from "react-router-dom"
import { ConfirmDialog } from "@/components/confirm-dialog"

const TITLE = "Leave without saving?"
const DESCRIPTION = "You have unsaved changes. If you leave now, they will be lost."

/** Native prompt on tab close / reload while `when` is true. */
export function useBeforeUnloadPrompt(when: boolean) {
  useEffect(() => {
    if (!when) return
    const h = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      // Older browsers need returnValue set to show the prompt.
      e.returnValue = ""
    }
    window.addEventListener("beforeunload", h)
    return () => window.removeEventListener("beforeunload", h)
  }, [when])
}

/**
 * Blocks in-app navigation (links, back/forward, navigate()) while `when` is true and asks
 * with a ConfirmDialog. Render the returned node anywhere in the editor.
 */
export function useUnsavedChangesGuard(when: boolean): ReactNode {
  useBeforeUnloadPrompt(when)
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      when &&
      (currentLocation.pathname !== nextLocation.pathname || currentLocation.search !== nextLocation.search)
  )
  return (
    <ConfirmDialog
      open={blocker.state === "blocked"}
      onOpenChange={(open) => {
        if (!open && blocker.state === "blocked") blocker.reset()
      }}
      title={TITLE}
      description={DESCRIPTION}
      cancelLabel="Keep editing"
      confirmLabel="Leave without saving"
      pendingLabel="Leaving…"
      onConfirm={() => {
        if (blocker.state === "blocked") blocker.proceed()
        return false
      }}
    />
  )
}

/**
 * For editors that close without navigating (sheets): `requestClose` closes at once when
 * clean, otherwise asks with a ConfirmDialog first. Also blocks navigation while dirty.
 */
export function useDiscardGuard(dirty: boolean, close: () => void): { requestClose: () => void; dialog: ReactNode } {
  const [asking, setAsking] = useState(false)
  const requestClose = useCallback(() => (dirty ? setAsking(true) : close()), [dirty, close])
  const navGuard = useUnsavedChangesGuard(dirty && !asking)
  const dialog = (
    <>
      {navGuard}
      <ConfirmDialog
        open={asking}
        onOpenChange={setAsking}
        title="Discard unsaved changes?"
        description="Your edits have not been saved and will be lost."
        cancelLabel="Keep editing"
        confirmLabel="Discard changes"
        pendingLabel="Discarding…"
        onConfirm={() => {
          setAsking(false)
          close()
          return false
        }}
      />
    </>
  )
  return { requestClose, dialog }
}
