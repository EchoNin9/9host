import { describe, expect, it } from "vitest"
import { NO_CHANGES_HINT, SAVED_PUBLISH_HINT, saveStatusText } from "@/lib/save-status"

describe("saveStatusText (JIN-185)", () => {
  it("explains a Save disabled because nothing changed", () => {
    expect(saveStatusText({ saving: false, dirty: false, savedAt: null })).toBe(NO_CHANGES_HINT)
  })
  it("after a save, shows only the publish hint", () => {
    expect(saveStatusText({ saving: false, dirty: false, savedAt: 1 })).toBe(SAVED_PUBLISH_HINT)
  })
  it("dirty (including dirty with errors) is never 'No changes'", () => {
    expect(saveStatusText({ saving: false, dirty: true, savedAt: null })).toBe("Unsaved changes")
    expect(saveStatusText({ saving: false, dirty: true, savedAt: 1 })).toBe("Unsaved changes")
  })
  it("saving wins", () => {
    expect(saveStatusText({ saving: true, dirty: true, savedAt: null })).toBe("Saving…")
  })
})
