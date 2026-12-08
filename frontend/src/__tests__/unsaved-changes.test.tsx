/**
 * T-58: unsaved-changes guard. In-app navigation away from a dirty editor opens the app's
 * ConfirmDialog (not window.confirm); tab close keeps the native beforeunload prompt.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { useState } from "react"
import { createMemoryRouter, Link, RouterProvider } from "react-router-dom"
import { useDiscardGuard, useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes-guard"
import pagesEditorSource from "@/components/content-editors/pages-editor.tsx?raw"
import postsEditorSource from "@/components/content-editors/posts-editor.tsx?raw"
import pageEditorSource from "@/pages/page-editor.tsx?raw"
import templateEditorSource from "@/pages/admin-template-editor.tsx?raw"

function Editor({ initiallyDirty = false }: { initiallyDirty?: boolean }) {
  const [dirty, setDirty] = useState(initiallyDirty)
  const guard = useUnsavedChangesGuard(dirty)
  return (
    <div>
      <h1>Editor</h1>
      <button onClick={() => setDirty(true)}>Type something</button>
      <button onClick={() => setDirty(false)}>Save</button>
      <Link to="/elsewhere">Go elsewhere</Link>
      {guard}
    </div>
  )
}

function renderEditor(initiallyDirty = false) {
  const router = createMemoryRouter(
    [
      { path: "/edit", element: <Editor initiallyDirty={initiallyDirty} /> },
      { path: "/elsewhere", element: <h1>Elsewhere</h1> },
    ],
    { initialEntries: ["/edit"] }
  )
  render(<RouterProvider router={router} />)
  return router
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe("useUnsavedChangesGuard", () => {
  it("navigates without a dialog when there are no unsaved changes", async () => {
    const confirmSpy = vi.spyOn(window, "confirm")
    renderEditor(false)
    fireEvent.click(screen.getByRole("link", { name: "Go elsewhere" }))
    expect(await screen.findByRole("heading", { name: "Elsewhere" })).toBeTruthy()
    expect(screen.queryByRole("alertdialog")).toBeNull()
    expect(confirmSpy).not.toHaveBeenCalled()
  })

  it("opens the ConfirmDialog (not window.confirm) when leaving with unsaved changes", async () => {
    const confirmSpy = vi.spyOn(window, "confirm")
    const router = renderEditor(true)
    fireEvent.click(screen.getByRole("link", { name: "Go elsewhere" }))
    const dialog = await screen.findByRole("alertdialog")
    expect(dialog.textContent).toMatch(/unsaved changes/i)
    expect(router.state.location.pathname).toBe("/edit")
    expect(confirmSpy).not.toHaveBeenCalled()
  })

  it("leaves when the user confirms", async () => {
    const router = renderEditor(true)
    fireEvent.click(screen.getByRole("link", { name: "Go elsewhere" }))
    fireEvent.click(await screen.findByRole("button", { name: "Leave without saving" }))
    expect(await screen.findByRole("heading", { name: "Elsewhere" })).toBeTruthy()
    expect(router.state.location.pathname).toBe("/elsewhere")
  })

  it("stays when the user cancels", async () => {
    const router = renderEditor(true)
    fireEvent.click(screen.getByRole("link", { name: "Go elsewhere" }))
    fireEvent.click(await screen.findByRole("button", { name: "Keep editing" }))
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
    expect(router.state.location.pathname).toBe("/edit")
    expect(screen.getByRole("heading", { name: "Editor" })).toBeTruthy()
  })

  it("traps focus in the dialog, cancels on Escape and returns focus to the trigger", async () => {
    const router = renderEditor(true)
    const link = screen.getByRole("link", { name: "Go elsewhere" })
    link.focus()
    fireEvent.click(link)
    const dialog = await screen.findByRole("alertdialog")
    // Focus moves into the dialog (Radix FocusScope keeps it there while open).
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true))
    fireEvent.keyDown(document.activeElement!, { key: "Escape" })
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
    expect(router.state.location.pathname).toBe("/edit")
    await waitFor(() => expect(document.activeElement).toBe(link))
  })

  it("does not fire after the changes are saved", async () => {
    renderEditor(true)
    fireEvent.click(screen.getByRole("button", { name: "Save" }))
    fireEvent.click(screen.getByRole("link", { name: "Go elsewhere" }))
    expect(await screen.findByRole("heading", { name: "Elsewhere" })).toBeTruthy()
    expect(screen.queryByRole("alertdialog")).toBeNull()
  })

  it("keeps the native beforeunload prompt for tab close only while dirty", () => {
    renderEditor(false)
    const clean = new Event("beforeunload", { cancelable: true })
    window.dispatchEvent(clean)
    expect(clean.defaultPrevented).toBe(false)

    fireEvent.click(screen.getByRole("button", { name: "Type something" }))
    const dirty = new Event("beforeunload", { cancelable: true })
    window.dispatchEvent(dirty)
    expect(dirty.defaultPrevented).toBe(true)
  })
})

function SheetHarness({ dirty }: { dirty: boolean }) {
  const [open, setOpen] = useState(true)
  const { requestClose, dialog } = useDiscardGuard(dirty, () => setOpen(false))
  return (
    <div>
      <p>{open ? "Sheet open" : "Sheet closed"}</p>
      <button onClick={requestClose}>Close sheet</button>
      {dialog}
    </div>
  )
}

function renderSheet(dirty: boolean) {
  const router = createMemoryRouter([{ path: "/", element: <SheetHarness dirty={dirty} /> }])
  render(<RouterProvider router={router} />)
}

describe("useDiscardGuard (sheet editors)", () => {
  it("closes immediately when clean", () => {
    renderSheet(false)
    fireEvent.click(screen.getByRole("button", { name: "Close sheet" }))
    expect(screen.getByText("Sheet closed")).toBeTruthy()
    expect(screen.queryByRole("alertdialog")).toBeNull()
  })

  it("asks with the ConfirmDialog when dirty; cancel keeps it open, confirm discards", async () => {
    const confirmSpy = vi.spyOn(window, "confirm")
    renderSheet(true)
    fireEvent.click(screen.getByRole("button", { name: "Close sheet" }))
    await screen.findByRole("alertdialog")
    fireEvent.click(screen.getByRole("button", { name: "Keep editing" }))
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
    expect(screen.getByText("Sheet open")).toBeTruthy()

    fireEvent.click(screen.getByRole("button", { name: "Close sheet" }))
    await act(async () => {
      fireEvent.click(await screen.findByRole("button", { name: "Discard changes" }))
    })
    expect(screen.getByText("Sheet closed")).toBeTruthy()
    expect(confirmSpy).not.toHaveBeenCalled()
  })
})

describe("every editor with unsaved state uses the guard", () => {
  it.each([
    ["page editor", pageEditorSource],
    ["template editor", templateEditorSource],
    ["pages sheet", pagesEditorSource],
    ["posts sheet", postsEditorSource],
  ])("%s", (_name, src) => {
    expect(src).toMatch(/use(UnsavedChanges|Discard)Guard\(/)
    expect(src).not.toMatch(/\bconfirm\(\s*["'`]/)
    // The hook owns beforeunload now; no editor wires its own.
    expect(src).not.toMatch(/beforeunload/)
  })
})
