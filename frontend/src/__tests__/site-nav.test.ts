/**
 * T-49: the menu editor model (editor/site-nav.ts). Every operation must produce a `nav` that
 * api/site_nav.py validate_nav accepts, and the client checks mirror its limits and messages.
 */
import { describe, expect, it } from "vitest"
import {
  addItem,
  canIndent,
  canOutdent,
  dropAt,
  fromNav,
  fromAutoEntries,
  indent,
  itemForPath,
  move,
  moveTo,
  navErrors,
  navPayload,
  outdent,
  remove,
  rename,
  toggleHidden,
  NAV_LIMITS,
  type MenuState,
} from "@/editor/site-nav"

const page = (path: string) => ({ kind: "page" as const, path })

function state(): MenuState {
  return fromNav({
    auto_add: true,
    items: [
      { link: page("about") },
      { label: "Services", children: [{ label: "Design", link: page("design") }] },
      { link: { kind: "external", url: "https://shop.example.com", new_tab: true }, label: "Shop" },
      { link: page("old"), hidden: true },
    ],
  })
}

const ids = (s: MenuState) => s.items.map((i) => i.id)

describe("fromNav / navPayload", () => {
  it("round-trips the stored shape without client ids", () => {
    const s = state()
    expect(navPayload(s)).toEqual({
      auto_add: true,
      items: [
        { link: { kind: "page", path: "about" } },
        { label: "Services", children: [{ label: "Design", link: { kind: "page", path: "design" } }] },
        { label: "Shop", link: { kind: "external", url: "https://shop.example.com", new_tab: true } },
        { link: { kind: "page", path: "old" }, hidden: true },
      ],
    })
    expect(JSON.stringify(navPayload(s))).not.toContain('"id"')
  })

  it("drops the dense defaults Python stores (path '', url '', new_tab false)", () => {
    const s = fromNav({ items: [{ link: { kind: "blog", path: "", url: "", new_tab: false } }] })
    expect(navPayload(s).items).toEqual([{ link: { kind: "blog" } }])
    expect(s.autoAdd).toBe(true)
  })

  it("keeps new_tab on page and post links through load -> unrelated edit -> payload", () => {
    // Python stores new_tab on every kind (an own-host web link becomes {kind: page, new_tab: true})
    // and renders target=_blank for it: dropping it on an unrelated save would change the live site.
    const s = fromNav({
      items: [
        { link: { kind: "page", path: "about", url: "", new_tab: true } },
        { label: "Hello", link: { kind: "post", path: "hello", url: "", new_tab: true } },
        { label: "G", children: [{ link: { kind: "blog", path: "", url: "", new_tab: true } }] },
        { link: { kind: "page", path: "team", url: "", new_tab: false } },
      ],
    })
    const edited = rename(s, s.items[3].id, "Our team")
    expect(navPayload(edited).items).toEqual([
      { link: { kind: "page", path: "about", new_tab: true } },
      { label: "Hello", link: { kind: "post", path: "hello", new_tab: true } },
      { label: "G", children: [{ link: { kind: "blog", new_tab: true } }] },
      { label: "Our team", link: { kind: "page", path: "team" } },
    ])
  })

  it("keeps an empty group (Python accepts it; it just renders nothing)", () => {
    const s = fromNav({ auto_add: false, items: [{ label: "More", children: [] }] })
    expect(navPayload(s)).toEqual({ auto_add: false, items: [{ label: "More", children: [] }] })
  })
})

describe("reorder", () => {
  it("moves a top-level item up and down, and stops at the ends", () => {
    const s = state()
    const [a, b] = ids(s)
    expect(ids(move(s, b, -1)).slice(0, 2)).toEqual([b, a])
    expect(ids(move(s, a, -1))).toEqual(ids(s))
    const last = ids(s).at(-1)!
    expect(ids(move(s, last, 1))).toEqual(ids(s))
  })

  it("moves a child within its group", () => {
    const s0 = state()
    const s = indent(s0, s0.items[2].id) // Shop under Services
    const group = s.items[1]
    const [design, shop] = group.children!.map((c) => c.id)
    const moved = move(s, shop, -1)
    expect(moved.items[1].children!.map((c) => c.id)).toEqual([shop, design])
  })

  it("drag-and-drop moveTo places a link inside a group, never a group inside a group", () => {
    const s = state()
    const about = s.items[0].id
    const group = s.items[1].id
    const dropped = moveTo(s, about, group, 0)
    expect(dropped.items[0].id).toBe(group)
    expect(dropped.items[0].children![0].id).toBe(about)
    // a group dropped into another group is refused (depth 3)
    const twoGroups = fromNav({ items: [{ label: "A", children: [] }, { label: "B", children: [] }] })
    expect(moveTo(twoGroups, twoGroups.items[1].id, twoGroups.items[0].id, 0)).toBe(twoGroups)
  })
})

describe("drop positions", () => {
  it("dropAt uses the list as it is before the move", () => {
    const s = fromNav({ items: [{ link: page("a") }, { link: page("b") }, { link: page("c") }] })
    const [a, b, c] = ids(s)
    expect(ids(dropAt(s, a, null, 2))).toEqual([b, a, c])
    expect(ids(dropAt(s, a, null, 3))).toEqual([b, c, a])
    expect(ids(dropAt(s, c, null, 0))).toEqual([c, a, b])
    expect(ids(dropAt(s, b, null, 1))).toEqual([a, b, c])
  })
})

describe("rename / hide / remove / add", () => {
  it("renames: a blank label on a page link goes back to the page title (no label sent)", () => {
    const s = state()
    const about = s.items[0].id
    expect(navPayload(rename(s, about, "  About   us ")).items[0]).toEqual({ label: "About us", link: page("about") })
    expect(navPayload(rename(rename(s, about, "x"), about, "  ")).items[0]).toEqual({ link: page("about") })
  })

  it("hides and shows an item", () => {
    const s = state()
    const about = s.items[0].id
    expect(navPayload(toggleHidden(s, about)).items[0]).toEqual({ link: page("about"), hidden: true })
    expect(navPayload(toggleHidden(toggleHidden(s, about), about)).items[0]).toEqual({ link: page("about") })
  })

  it("removes an item, or a child", () => {
    const s = state()
    expect(navPayload(remove(s, s.items[0].id)).items).toHaveLength(3)
    const child = s.items[1].children![0].id
    expect(navPayload(remove(s, child)).items[1]).toEqual({ label: "Services", children: [] })
  })

  it("adds a page, a built-in section and an external link at the end", () => {
    let s = fromNav({ items: [] })
    s = addItem(s, { link: page("contact") })
    s = addItem(s, { link: { kind: "events" } })
    s = addItem(s, { label: "Shop", link: { kind: "external", url: "https://shop.example.com" } })
    expect(navPayload(s).items).toEqual([
      { link: page("contact") },
      { link: { kind: "events" } },
      { label: "Shop", link: { kind: "external", url: "https://shop.example.com" } },
    ])
  })
})

describe("nesting (one dropdown level)", () => {
  it("nests under a link item by turning it into a group whose first child keeps its link (ADR-0004 §4)", () => {
    const s = fromNav({ items: [{ link: page("about") }, { link: page("team") }] })
    const out = indent(s, s.items[1].id, { "page:about": "About" })
    expect(navPayload(out).items).toEqual([
      { label: "About", children: [{ link: page("about") }, { link: page("team") }] },
    ])
  })

  it("keeps the parent's custom label and hidden flag on the group", () => {
    const s = fromNav({ items: [{ label: "Who", link: page("about"), hidden: true }, { link: page("team") }] })
    expect(navPayload(indent(s, s.items[1].id)).items).toEqual([
      { label: "Who", hidden: true, children: [{ label: "Who", link: page("about") }, { link: page("team") }] },
    ])
  })

  it("nests under an existing group, appending at the end", () => {
    const s = state()
    const out = indent(s, s.items[2].id)
    expect(navPayload(out).items[1]).toEqual({
      label: "Services",
      children: [
        { label: "Design", link: page("design") },
        { label: "Shop", link: { kind: "external", url: "https://shop.example.com", new_tab: true } },
      ],
    })
  })

  it("un-nests a child to just after its group", () => {
    const s = state()
    const out = outdent(s, s.items[1].children![0].id)
    expect(navPayload(out).items.slice(1, 3)).toEqual([
      { label: "Services", children: [] },
      { label: "Design", link: page("design") },
    ])
  })

  it("cannot produce depth 3: groups and children cannot be indented, the first item has no parent", () => {
    const s = state()
    expect(canIndent(s, s.items[0].id)).toBe(false) // first item
    expect(canIndent(s, s.items[1].id)).toBe(false) // a group
    expect(canIndent(s, s.items[1].children![0].id)).toBe(false) // already a child
    expect(canIndent(s, s.items[2].id)).toBe(true)
    expect(indent(s, s.items[1].id)).toBe(s)
    expect(indent(s, s.items[1].children![0].id)).toBe(s)
    // an item with children is a group: it can never be dropped under another item
    const deep = moveTo(s, s.items[1].id, s.items[2].id, 0)
    expect(deep).toBe(s)
    for (const item of navPayload(s).items) for (const c of "children" in item ? item.children : []) expect(c).not.toHaveProperty("children")
  })

  it("refuses to nest a ninth child or un-nest a thirteenth top-level item", () => {
    const kids = Array.from({ length: NAV_LIMITS.children }, (_, i) => ({ link: page(`p${i}`) }))
    const s = fromNav({ items: [{ label: "G", children: kids }, { link: page("x") }] })
    expect(canIndent(s, s.items[1].id)).toBe(false)
    const tops = Array.from({ length: NAV_LIMITS.items - 1 }, (_, i) => ({ link: page(`t${i}`) }))
    const full = fromNav({ items: [{ label: "G", children: [{ link: page("c") }] }, ...tops] })
    expect(canOutdent(full, full.items[0].children![0].id)).toBe(false)
  })
})

describe("nesting never builds an unsaveable menu", () => {
  it("cuts a long page title to the 60-character label limit", () => {
    const s = fromNav({ items: [{ link: page("about") }, { link: page("team") }] })
    const out = indent(s, s.items[1].id, { "page:about": "A".repeat(80) })
    expect(navPayload(out).items[0]).toMatchObject({ label: "A".repeat(60) })
    expect(navErrors(out)).toEqual([])
  })

  it("refuses to nest under a link at 60 items in total", () => {
    const groups = Array.from({ length: 6 }, (_, g) => ({
      label: `G${g}`,
      children: Array.from({ length: 8 }, (_, i) => ({ link: page(`g${g}c${i}`) })),
    }))
    const links = Array.from({ length: 6 }, (_, i) => ({ link: page(`l${i}`) }))
    const s = fromNav({ items: [...groups, ...links] }) // 54 + 6 = 60
    expect(canIndent(s, s.items[7].id)).toBe(false)
  })
})

describe("customise from the automatic menu", () => {
  it("copies the auto-nav entries into page / section links with no labels", () => {
    const s = fromAutoEntries([
      { label: "About", href: "/about/", source: "auto", resolved: true, hidden: false, children: [] },
      { label: "Blog", href: "/blog/", source: "auto", resolved: true, hidden: false, children: [] },
      { label: "Gallery", href: "/gallery/", source: "auto", resolved: true, hidden: false, children: [] },
    ])
    expect(navPayload(s)).toEqual({
      auto_add: true,
      items: [{ link: page("about") }, { link: { kind: "blog" } }, { link: { kind: "gallery" } }],
    })
  })

  it("does not exceed 12 top-level items (the rest stay automatic)", () => {
    const entries = Array.from({ length: 15 }, (_, i) => ({
      label: `P${i}`, href: `/p${i}/`, source: "auto" as const, resolved: true, hidden: false, children: [],
    }))
    const s = fromAutoEntries(entries)
    expect(s.items).toHaveLength(12)
    expect(s.autoAdd).toBe(true)
  })
})

describe("client validation mirrors validate_nav", () => {
  it("accepts a valid menu", () => {
    expect(navErrors(state())).toEqual([])
  })

  it("catches an invalid external URL before submit", () => {
    for (const url of ["javascript:alert(1)", "example.com", "data:text/html,x", "https://a b"]) {
      const s = fromNav({ items: [{ label: "X", link: { kind: "external", url } }] })
      expect(navErrors(s)).toEqual([
        { id: s.items[0].id, path: "nav.items[0].link.url", message: "external links must be http(s):// or mailto:" },
      ])
    }
  })

  it("requires labels for external links and groups, and a page for page links", () => {
    const s = fromNav({
      items: [
        { link: { kind: "external", url: "https://x.example" } },
        { label: " ", children: [] },
        { link: { kind: "page", path: "" } },
      ],
    })
    expect(navErrors(s).map((e) => [e.path, e.message])).toEqual([
      ["nav.items[0].label", "required for external links"],
      ["nav.items[1].label", "must not be empty"],
      ["nav.items[2].link.path", "invalid path"],
    ])
  })

  it("label length (after collapsing spaces) and control characters", () => {
    const s = fromNav({ items: [{ label: "a".repeat(61), link: page("x") }, { label: "a\u0007b", link: page("y") }] })
    expect(navErrors(s).map((e) => e.message)).toEqual([
      "longer than 60 characters",
      "must not contain control characters",
    ])
  })

  it("item limits: 12 top-level, 8 children", () => {
    const tops = Array.from({ length: 13 }, (_, i) => ({ link: page(`t${i}`) }))
    expect(navErrors(fromNav({ items: tops }))[0]).toMatchObject({ path: "nav.items", message: "more than 12 items" })
    const kids = Array.from({ length: 9 }, (_, i) => ({ link: page(`c${i}`) }))
    expect(navErrors(fromNav({ items: [{ label: "G", children: kids }] }))[0]).toMatchObject({
      path: "nav.items[0].children",
      message: "more than 8 items",
    })
  })
})

describe("server error paths map to items", () => {
  it("finds the item for nav.items[i] and nav.items[i].children[j] paths", () => {
    const s = state()
    expect(itemForPath(s, "nav.items[2].link.url")).toBe(s.items[2].id)
    expect(itemForPath(s, "nav.items[1].children[0].label")).toBe(s.items[1].children![0].id)
    expect(itemForPath(s, "nav.items")).toBeNull()
    expect(itemForPath(s, "header.layout")).toBeNull()
  })
})
