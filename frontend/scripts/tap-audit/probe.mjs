// In-page measurement. `audit` is serialised into the page with page.evaluate, so it must stay
// self-contained (no imports, no closures over module scope).
//
// What it measures (JIN-183 plan v2, section D0):
//  1. Real hit area. Each target is scrolled to the middle of the screen, then elementFromPoint
//     is probed at the centre and at centre ± 21.5 px on both axes. A probe is a hit when it
//     resolves to the target or a descendant (a checkbox/radio's <label> counts as the target).
//     Pass = all five probes hit, i.e. an effective hit area at least 44 tall AND 44 wide.
//     When a target fails, the effective size is found by walking out from the centre in
//     0.5 px steps until the first miss.
//  2. Theft. Every interactive element (small, big, exempt) is probed at its visual centre and
//     at four points 2 px inside each corner (moved further in by a rounded corner's radius, so
//     a round button's corner probe lands on the button); each must resolve to the element or a
//     descendant. Inline elements that wrap are probed per line box.
//  3. Scroll extent: scrollWidth/scrollHeight against client size, for the document and every
//     element whose computed overflow isn't `visible`.
export function audit(opts = {}) {
  const HALF = 21.5
  const INTERACTIVE = [
    "a[href]", "button", "input:not([type=hidden])", "select", "textarea", "summary",
    "[role=button]", "[role=tab]", "[role=link]", "[role=switch]", "[role=checkbox]", "[role=radio]",
    "[role=menuitem]", "[role=menuitemcheckbox]", "[role=menuitemradio]", "[role=option]", "[role=combobox]", "[role=slider]",
  ].join(", ")
  const CS = (e, p) => getComputedStyle(e, p)
  const txt = (s) => String(s || "").replace(/\s+/g, " ").trim()
  const label = (e) => txt(e.getAttribute("aria-label") || (e.labels && e.labels[0] && e.labels[0].textContent) || e.textContent || e.getAttribute("placeholder") || e.getAttribute("title") || e.getAttribute("name") || e.value || "").slice(0, 60)
  const sel = (e) => {
    if (!e || e.nodeType !== 1) return String(e)
    let s = e.tagName.toLowerCase()
    if (e.id) s += "#" + e.id
    const slot = e.getAttribute("data-slot"); if (slot) s += `[data-slot=${slot}]`
    const role = e.getAttribute("role"); if (role) s += `[role=${role}]`
    const cl = [...e.classList].slice(0, 4).join("."); if (cl) s += "." + cl
    return s
  }
  const r2 = (n) => Math.round(n * 10) / 10
  const box = (r) => ({ x: r2(r.left), y: r2(r.top), w: r2(r.width), h: r2(r.height) })
  const visuallyHidden = (e, r) => {
    if (r.width <= 1.5 && r.height <= 1.5) return true
    const cs = CS(e)
    return /rect\(0(px)?,? 0(px)?,? 0(px)?,? 0(px)?\)/.test(cs.clip) || cs.clipPath === "inset(50%)"
  }

  // --- collect targets ---------------------------------------------------------------------
  const skipped = { zeroSize: 0, hiddenFromAT: 0, pointerEventsNone: 0, visuallyHidden: 0, offscreen: 0 }
  const skippedList = []
  const units = []
  const seen = new Set()
  const labelFor = (input) => input.labels && input.labels.length ? input.labels[0] : input.closest("label")
  for (const el of document.querySelectorAll(INTERACTIVE)) {
    if (seen.has(el)) continue
    seen.add(el)
    // A checkbox or radio's <label> counts as the target (JIN-183 D0). So does the label of a
    // colour input: the app's swatches are a label wrapping a transparent <input type=color>.
    const isCheck = el.matches("input[type=checkbox], input[type=radio], input[type=color]")
    const lab = isCheck ? labelFor(el) : null
    const probeEl = lab && (visuallyHidden(el, el.getBoundingClientRect()) || lab.contains(el)) ? lab : el
    if (probeEl !== el) seen.add(probeEl)
    const r = probeEl.getBoundingClientRect()
    const cs = CS(probeEl)
    const why =
      // checkVisibility() is false inside a closed <details> (content-visibility), which still
      // reports a box in Chromium.
      r.width === 0 || r.height === 0 || cs.visibility === "hidden" || cs.visibility === "collapse" || (probeEl.checkVisibility && !probeEl.checkVisibility({ visibilityProperty: true })) ? "zeroSize"
      : el.closest("[inert], [aria-hidden=true]") ? "hiddenFromAT"
      : cs.pointerEvents === "none" || CS(el).pointerEvents === "none" ? "pointerEventsNone"
      : probeEl === el && visuallyHidden(el, r) ? "visuallyHidden"
      : null
    if (why) {
      skipped[why]++
      if (why !== "zeroSize" && why !== "hiddenFromAT") skippedList.push({ why, el: sel(el), label: label(el), disabled: !!el.disabled })
      continue
    }
    units.push({ el, probeEl, hitSet: isCheck ? [el, ...new Set([...(el.labels || []), ...(lab ? [lab] : [])])] : [el] })
  }
  // Labels of visible checkboxes/radios that are separate from their control are theft-probed too.
  const theftOnly = []
  for (const u of units) {
    if (u.probeEl !== u.el) continue
    if (!u.el.matches("input[type=checkbox], input[type=radio]")) continue
    for (const lab of u.el.labels || []) if (!seen.has(lab) && !lab.contains(u.el)) { seen.add(lab); const r = lab.getBoundingClientRect(); if (r.width && r.height) theftOnly.push({ el: lab, probeEl: lab, hitSet: [lab, u.el], labelOnly: true }) }
  }

  // --- running-text exemption ------------------------------------------------------------
  // A link is exempt when it is display:inline, sits (through inline elements only) in a <p> or
  // <li>, and that block has at least 40 characters of text that isn't link text: a real
  // sentence. "Don't have an account? Create one" (22 characters besides the link) is NOT exempt.
  const runningText = (el) => {
    if (el.tagName !== "A" || CS(el).display !== "inline") return null
    let b = el.parentElement
    while (b && /^inline/.test(CS(b).display) && b.tagName !== "P" && b.tagName !== "LI") b = b.parentElement
    if (!b || !/^(P|LI)$/.test(b.tagName)) return null
    let rest = txt(b.textContent)
    for (const a of b.querySelectorAll("a, button")) rest = rest.replace(txt(a.textContent), " ")
    rest = txt(rest)
    return rest.length >= 40 ? rest.slice(0, 80) : null
  }

  // --- probing helpers -----------------------------------------------------------------------
  const inSet = (hit, set) => !!hit && set.some((t) => t === hit || t.contains(hit))
  const at = (x, y) => (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight ? null : document.elementFromPoint(x, y))
  const center = (u) => { const r = u.probeEl.getBoundingClientRect(); return { r, cx: r.left + r.width / 2, cy: r.top + r.height / 2 } }
  const bringToMiddle = (e) => { try { e.scrollIntoView({ block: "center", inline: "center", behavior: "instant" }) } catch { e.scrollIntoView() } }
  const walk = (u, cx, cy, dx, dy, max) => { let d = 0; for (let s = 0.5; s <= max; s += 0.5) { if (!inSet(at(cx + dx * s, cy + dy * s), u.hitSet)) break; d = s } return d }

  const small = [], exempt = [], theft = [], covered = []
  let passed = 0
  for (const u of units) {
    const rt = runningText(u.el)
    bringToMiddle(u.probeEl)
    const { r, cx, cy } = center(u)
    // Parked off-screen (a skip link at top:-100px until focused): can't be tapped as it stands.
    // Listed under skipped, not measured; it also gets no theft probe.
    if (r.bottom <= 0 || r.right <= 0 || r.top >= innerHeight || r.left >= innerWidth) {
      skipped.offscreen++; skippedList.push({ why: "offscreen", el: sel(u.el), label: label(u.el), box: box(r) }); u.offscreen = true; continue
    }
    // Under an open overlay (opts.overlay) and not part of it: covered while it's open. Its size
    // is measured in the state without the overlay, so it's not counted as small here.
    const ovl = opts.overlay ? document.querySelector(opts.overlay) : null
    if (ovl && !ovl.contains(u.probeEl)) { const h = at(cx, cy); if (h && ovl.contains(h)) { u.covered = true; continue } }
    const base = { el: sel(u.el), probe: u.probeEl === u.el ? undefined : sel(u.probeEl), label: label(u.el), box: box(r), disabled: !!u.el.disabled || u.el.getAttribute("aria-disabled") === "true" || undefined }
    if (rt) { exempt.push({ ...base, sentence: rt }); continue }
    const pts = { centre: [cx, cy], up: [cx, cy - HALF], down: [cx, cy + HALF], left: [cx - HALF, cy], right: [cx + HALF, cy] }
    const misses = {}, missEls = []
    for (const [k, [x, y]] of Object.entries(pts)) { const h = at(x, y); if (!inSet(h, u.hitSet)) { misses[k] = h ? sel(h) : "(off-screen)"; missEls.push(h) } }
    if (!Object.keys(misses).length) { passed++; continue }
    // Partly under the open overlay, and every miss lands on the overlay: covered, by the same
    // rule as the theft probe below (its size is measured in the state without the overlay).
    if (ovl && !ovl.contains(u.probeEl) && missEls.every((h) => h && ovl.contains(h))) { u.covered = true; continue }
    const maxH = Math.min(400, r.width / 2 + 40), maxV = Math.min(400, r.height / 2 + 40)
    const centreHit = !("centre" in misses)
    const L = centreHit ? walk(u, cx, cy, -1, 0, maxH) : 0, R = centreHit ? walk(u, cx, cy, 1, 0, maxH) : 0
    const T = centreHit ? walk(u, cx, cy, 0, -1, maxV) : 0, B = centreHit ? walk(u, cx, cy, 0, 1, maxV) : 0
    const effW = centreHit ? r2(L + R) : 0, effH = centreHit ? r2(T + B) : 0
    small.push({ ...base, effW, effH, tooNarrow: effW < 44, tooShort: effH < 44, misses })
  }

  // Theft probe on everything: centre plus four points 2 px inside each corner.
  for (const u of [...units, ...theftOnly]) {
    if (u.offscreen) continue
    const e = u.probeEl
    bringToMiddle(e)
    const cs = CS(e)
    const rects = CS(e).display === "inline" && e.getClientRects().length > 1 ? [...e.getClientRects()].filter((q) => q.width > 0 && q.height > 0) : [e.getBoundingClientRect()]
    const rad = (v, w, h) => { const [a, b = a] = v.split(" ").map((x) => (x.endsWith("%") ? NaN : parseFloat(x) || 0)); return Math.min(isNaN(a) ? w / 2 : a, isNaN(b) ? h / 2 : b) }
    const fails = []
    let unprobed = 0
    for (const q of rects) {
      const corner = (v) => Math.min(Math.max(2, rad(v, q.width, q.height) * (1 - Math.SQRT1_2) + 2), q.width / 2, q.height / 2)
      const iTL = corner(cs.borderTopLeftRadius), iTR = corner(cs.borderTopRightRadius), iBL = corner(cs.borderBottomLeftRadius), iBR = corner(cs.borderBottomRightRadius)
      const P = {
        centre: [q.left + q.width / 2, q.top + q.height / 2],
        topLeft: [q.left + iTL, q.top + iTL], topRight: [q.right - iTR, q.top + iTR],
        bottomLeft: [q.left + iBL, q.bottom - iBL], bottomRight: [q.right - iBR, q.bottom - iBR],
      }
      for (const [k, [x, y]] of Object.entries(P)) {
        if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) { unprobed++; continue }
        const h = document.elementFromPoint(x, y)
        if (!inSet(h, [e])) fails.push({ point: k, x: r2(x), y: r2(y), hit: h ? sel(h) : null, hitLabel: h ? label(h) : null })
      }
    }
    // In an open-overlay state (opts.overlay), an element the open overlay paints over is
    // "covered", which is expected while it's open, and is kept apart from theft. The overlay's
    // own items are still theft-probed normally.
    const ov = opts.overlay ? document.querySelector(opts.overlay) : null
    if (ov && !ov.contains(e) && fails.length && (u.covered || fails.every((f) => { const h = document.elementFromPoint(f.x, f.y); return h && ov.contains(h) }))) {
      covered.push({ el: sel(e), label: label(u.el), box: box(e.getBoundingClientRect()), points: fails.map((f) => f.point) })
      continue
    }
    if (fails.length) theft.push({ el: sel(e), label: label(u.el), box: box(e.getBoundingClientRect()), scrollY: Math.round(scrollY), fails, unprobed: unprobed || undefined })
  }

  window.scrollTo({ top: 0, left: 0, behavior: "instant" })
  return { counts: { targets: units.length, passed, small: small.length, exempt: exempt.length, theftChecked: units.filter((u) => !u.offscreen).length + theftOnly.length, theft: theft.length, covered: covered.length }, small, exempt, theft, covered, skipped, skippedList }
}

// Scroll extents. Run before `audit` (which scrolls things). Elements are keyed without their
// classes so a later run can be matched to the baseline even when a fix changes the classes:
// key = nearest ancestors with data-slot/stable id/role/aria-label + the element's own tag and
// those attributes, then an ordinal among identical keys in document order.
export function scrollExtents() {
  const CS = (e) => getComputedStyle(e)
  const stableId = (id) => id && !/radix|_r_|^:r|«|^\d/.test(id)
  const tagOf = (e) => {
    let s = e.tagName.toLowerCase()
    const slot = e.getAttribute("data-slot"), role = e.getAttribute("role"), al = e.getAttribute("aria-label"), sb = e.getAttribute("data-sidebar")
    if (stableId(e.id)) s += "#" + e.id
    if (slot) s += `[slot=${slot}]`
    if (sb) s += `[sidebar=${sb}]`
    if (role) s += `[role=${role}]`
    if (al) s += `[aria-label="${al.slice(0, 40)}"]`
    return s
  }
  const anchor = (e) => { const out = []; for (let p = e.parentElement; p && p !== document.body && out.length < 2; p = p.parentElement) { const t = tagOf(p); if (t !== p.tagName.toLowerCase()) out.unshift(t) } return out.join(" > ") }
  const doc = document.documentElement
  const out = { document: { scrollWidth: doc.scrollWidth, clientWidth: doc.clientWidth, scrollHeight: doc.scrollHeight, clientHeight: doc.clientHeight, extentX: Math.max(0, doc.scrollWidth - doc.clientWidth), extentY: Math.max(0, doc.scrollHeight - doc.clientHeight) }, elements: [] }
  const count = new Map()
  for (const e of document.querySelectorAll("body, body *")) {
    const cs = CS(e)
    if (cs.overflowX === "visible" && cs.overflowY === "visible") continue
    if (cs.display === "none") continue
    const base = (anchor(e) ? anchor(e) + " > " : "") + tagOf(e)
    const n = (count.get(base) || 0) + 1
    count.set(base, n)
    const ex = e.scrollWidth - e.clientWidth, ey = e.scrollHeight - e.clientHeight
    if (ex <= 0 && ey <= 0) continue
    const scrollable = (v) => v === "auto" || v === "scroll"
    out.elements.push({
      key: `${base} #${n}`,
      overflow: `${cs.overflowX}/${cs.overflowY}`,
      scrollableX: scrollable(cs.overflowX) && ex > 0, scrollableY: scrollable(cs.overflowY) && ey > 0,
      extentX: Math.max(0, ex), extentY: Math.max(0, ey),
      scrollWidth: e.scrollWidth, clientWidth: e.clientWidth, scrollHeight: e.scrollHeight, clientHeight: e.clientHeight,
      cls: [...e.classList].slice(0, 6).join(" "),
    })
  }
  return out
}

/**
 * Compare a run's scroll extents with a baseline's. NEW = an axis that had no extent in the
 * baseline (or an element the baseline didn't have) now has one; this fails. GREW = an axis
 * that already scrolled/clipped got larger; reported, and fails only with --strict.
 */
export function diffExtents(base, cur) {
  const out = { new: [], grew: [] }
  if (!base) return out
  for (const axis of ["X", "Y"]) {
    const was = base.document[`extent${axis}`], now = cur.document[`extent${axis}`]
    if (now > was) (was > 0 ? out.grew : out.new).push({ key: "document", axis: axis.toLowerCase(), was, now })
  }
  const idx = new Map(base.elements.map((e) => [e.key, e]))
  for (const e of cur.elements) {
    const b = idx.get(e.key)
    for (const axis of ["X", "Y"]) {
      const now = e[`extent${axis}`], was = b ? b[`extent${axis}`] : 0
      if (now <= was) continue
      const row = { key: e.key, axis: axis.toLowerCase(), overflow: e.overflow, was, now, cls: e.cls }
      ;(was > 0 ? out.grew : out.new).push(row)
    }
  }
  return out
}
