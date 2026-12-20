/**
 * JIN-308: Puck 0.24.0's CopyHostStyles copies the host <html> attributes into the canvas iframe,
 * `class="dark"` included, which pulls the admin's dark theme into the site preview. Our iframe
 * override renders as a portal child of CopyHostStyles, so our effect runs before Puck's and a
 * one-off remove gets undone; this removes `dark` now and again whenever the class attribute changes,
 * touching nothing else (so it can't loop). Returns the cleanup that stops watching.
 */
export function keepCanvasLight(doc: Document): () => void {
  const html = doc.documentElement
  html.classList.remove("dark")
  const observer = new MutationObserver(() => {
    if (html.classList.contains("dark")) html.classList.remove("dark")
  })
  observer.observe(html, { attributes: true, attributeFilter: ["class"] })
  return () => observer.disconnect()
}
