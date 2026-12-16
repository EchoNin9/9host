/** Text for a settings page's aria-live save-status slot (Site style, Menu, Header & footer). */
export const SAVED_PUBLISH_HINT = "Saved. Publish to update the live site."
export const NO_CHANGES_HINT = "No changes to save"

/**
 * One message at a time. "No changes to save" explains a disabled Save only when the reason is
 * "nothing changed" (JIN-185); it never replaces the post-save publish hint, and a Save disabled
 * by errors keeps "Unsaved changes" while the page shows the errors themselves.
 */
export function saveStatusText({ saving, dirty, savedAt }: { saving: boolean; dirty: boolean; savedAt: number | null }): string {
  if (saving) return "Saving…"
  if (dirty) return "Unsaved changes"
  if (savedAt) return SAVED_PUBLISH_HINT
  return NO_CHANGES_HINT
}
