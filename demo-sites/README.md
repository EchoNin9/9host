# Demo sites (JIN-440)

The live template demos at `https://<template>.echo9.net`, one per platform template, all in tenant `e9demo`.

- `content/<slug>.json`: one file per site, in the format below. **The JSON is the source of truth.**
  `scripts/seed_demo_sites.py` makes the live site match it, so edits made in the editor are overwritten
  on the next run. To change a demo, change its JSON and re-run the script.
- `assets/<slug>/`: the site's images, WebP only, with `assets/<slug>/MANIFEST.md` (one row per file:
  file, source URL or generator + prompt, licence, author, date).
- `content/_example.json`: a small worked example of every section. It is not a real site; the script skips
  files whose name starts with `_`.

The script calls only the public HTTP API (the same calls the editor makes), as an e9demo admin. How to run it:
`docs/BATCH_JOBS.md` ("Demo sites seed").

## File format (`schema: 1`)

Top-level keys, all optional except `schema` and `site`. Unknown keys are an error, except keys starting
with `_` at any level (for notes, e.g. `"_note": "..."`), which the script strips before sending.

```jsonc
{
  "schema": 1,
  "site":     { ... },   // identity: slug, name, template, logo
  "style":    { ... },   // site style (colours, fonts, radius, spacing, button)
  "header":   { ... },   // header layout overrides
  "footer":   { ... },   // footer layout, text, links, columns, social
  "nav":      { ... },   // custom menu; omit for the automatic menu
  "media":    [ ... ],   // images, each with a symbolic "ref"
  "pages":    [ ... ],   // pages, each a list of blocks
  "posts":    [ ... ],   // blog posts (blog module)
  "events":   [ ... ],   // events (events module)
  "home_page": "_home",  // optional, avoid: see "pages"
  "page_order": [ ... ]  // optional: page paths in menu order; default = the order of "pages"
}
```

### `site`

| Key | Required | Notes |
|---|---|---|
| `slug` | yes | Must equal the file name and the template slug, e.g. `musician-band`. This is the hostname. |
| `name` | yes | The fictional brand's name (shown in the header and `<title>`). |
| `template` | yes | Platform template slug. The script pins the site to the template's latest published version (`template-update`) whenever a newer one is published. |
| `logo` | no | A media `ref` (see `media`). Sets the header logo. |

### `style`

Sent as the site `style` (a full replace). Either name a preset from
`frontend/src/editor/style-presets.ts`, or give explicit values, or both (explicit values win):

```json
"style": { "palette": "midnight", "pairing": "poster", "radius": "md", "spacing": "relaxed", "button": "pill" }
```

- `palette`: a `PALETTES` id; expands to `primary`, `secondary`, `accent`, `bg`, `text`.
- `pairing`: a `PAIRINGS` id; expands to `heading_font`, `body_font`.
- Explicit keys: `primary`, `secondary`, `accent`, `bg`, `text` (`#rrggbb`), `heading_font`, `body_font`
  (font catalogue keys, `api/fonts/catalog.py`), `radius` (`none|sm|md|lg`), `spacing`
  (`compact|normal|relaxed`), `button` (`outline|pill|soft`). Rules: `docs/SCHEMA.md` "style".

### `header`, `footer`, `nav`

Sent as-is on the site `PUT` (each one a full replace; omit a key to inherit the template's). Shapes, enums
and limits: `docs/SCHEMA.md` "Header and footer config" and "`nav`".

- `header`: `{layout: classic|centered|minimal|split, sticky, show_logo, show_title}`.
- `footer`: `{layout: simple|columns|social, text, links, columns, social, show_copyright}`. **Every demo
  footer** shows `Demo site built on 9host by Echo9` exactly once (JIN-497): either as the label of a link to
  `https://echo9.net/` (in `links` or a column; the shipped sites do this) or in `text`, never both and
  never twice. That label is reserved for the echo9.net link.
- `nav`: `{auto_add, items}`. Items link with the block `link` shape:
  `{"kind": "page", "path": "about"}`, `{"kind": "home"}`, `{"kind": "blog"}`, `{"kind": "events"}`,
  `{"kind": "gallery"}`, `{"kind": "post", "path": "<post slug>"}`, `{"kind": "external", "url": "https://…", "new_tab": true}`.
  A group is `{"label": "More", "children": [ … ]}` (one dropdown level).

`path`, `url` and `new_tab` may be omitted in any `link`; the API fills the defaults (`""`, `false`).

### `media`

```json
"media": [
  { "ref": "hero-stage", "file": "hero-stage.webp", "caption": "The band on stage under blue lights", "sort_order": 1 },
  { "ref": "logo", "file": "logo.webp", "in_gallery": false, "caption": "Nightjar Static logo" }
]
```

| Key | Required | Notes |
|---|---|---|
| `ref` | yes | Symbolic name, unique in the file, `[a-z0-9-]`. Used as `"@<ref>"` wherever a media id goes. |
| `file` | yes | File name in `demo-sites/assets/<slug>/`. Lower-case `[a-z0-9-]` + `.webp`, unique in the file, at most 10 MB. |
| `caption` | yes | At most 500 characters. Becomes the alt text and the gallery caption. Every image with `in_gallery` not `false` is listed on `/gallery/` (and the gallery is in the menu) when the gallery module is on, so write a real caption. |
| `sort_order` | no | Gallery order (a whole number). |
| `in_gallery` | no | `true` (the default) or `false`, nothing else. `false` keeps the image off `/gallery/` and out of a Gallery block with `source: all`; blocks that name it by `@ref` (Image, LogoRow, backgrounds, `seo.image`) still show it. **Set `false` on `site.logo` and every LogoRow logo** (a test checks): logos are cropped into photo tiles otherwise. The script always sends the value, so the file wins over the editor's "show in gallery" setting. If the file hides any image and the API doesn't return `in_gallery` (an API before JIN-552), the script stops before writing anything. |

**Media references.** Anywhere the API expects a media id (`{"media_id": …}` in block props, `section.bg_image`,
`seo.image`), write `{"media_id": "@<ref>"}`. After uploading, the script replaces each `@<ref>` with the
server's media id. An unknown ref is an error before anything is sent. Existing media is matched by its file
name (the uploaded `s3_key` ends in `-<file>`), so re-runs never upload a file twice; change the file name to
replace an image.

### `pages`

```json
{
  "path": "_home",
  "title": "Home",
  "seo": { "title": "Nightjar Static — live in every city", "description": "…", "image": { "media_id": "@hero-stage" } },
  "blocks": [
    { "type": "Hero", "props": { "heading": "…", "image": { "media_id": "@hero-stage" }, "layout": "split-left" } }
  ]
}
```

| Key | Required | Notes |
|---|---|---|
| `path` | yes | `_home` (the home page) or a slug: lower-case letters, digits and hyphens, starting and ending with a letter or digit (**no `_`**), at most 100 characters. Not `blog`, `posts`, `events`, `gallery` or a reserved path (`api/reserved_slugs.py`: `settings`, `admin`, `login`, `assets`, …). |
| `title` | yes | Page title (menu label for the automatic menu), at most 200 characters. |
| `seo` | yes | `{title (≤ 70), description (≤ 200), image?: {media_id}, noindex?}`. Every brand page sets a title and description. |
| `blocks` | yes | The page's blocks, in order: `{type, props}`. |
| `root` | no | Doc root props `{title?, meta_description?}`; normally leave it out and use `seo`. |

- Block types, props and variants: `docs/TEMPLATES.md` and `api/blocks/catalog.py` (`BLOCKS`). Every block
  takes the common `section` prop (`bg`, `bg_image`, `overlay`, `width`, `padding`, `align`, `heading_font`,
  `body_font`). `Columns` holds child blocks in `props.col_0`, `props.col_1`, `props.col_2`.
- Use only block types in the template's `allowed_blocks`; the script fails on any other type.
- **`/blocks/` showcase page:** `{"path": "blocks", "title": "Blocks", "seo": {"title": "…", "description": "…", "noindex": true}, …}`
  holds the allowed blocks that don't fit the brand pages. It must have `"noindex": true` and should not be in
  `nav` (use a footer link if it should be reachable).
- Every page is written as published. Pages not in the file are deleted, including any the template seeded.

### `posts`

```json
{ "slug": "new-single-out-now", "title": "New single out now", "body": "<p>HTML, sanitised on save.</p>" }
```

Matched by `slug` (unique; same rule as a page path, so no `_`). `title` at most 200 characters. Written as published. Platform limits: no excerpt, no featured image, and the date
shown is the publish date, so don't write date-dependent copy.

### `events`

```json
{ "title": "Friday late show", "event_date": "Every Friday, 9pm", "venue": "The Lantern Room", "location": "Harbour Street" }
```

Matched by `title` (unique). `title`, `venue` and `location` at most 200 characters. `event_date` is free text (at most 40 characters) and never expires: use
evergreen wording ("Every Friday", "Spring tour"), not a calendar date.

### Convergence

On `--apply` the script makes the site match the file: it creates what is missing, updates what differs,
and **deletes** pages, posts, events and media that are not in the file. Leaving `posts`, `events` or
`media` out of the file (or `[]`) deletes all of that kind. `nav`, `header` and `footer` that are left out
are removed from the site (it falls back to the template's). Then it publishes the site, and only after a
successful publish deletes the media the file no longer has (so a failed run never leaves live pages pointing
at deleted images), then publishes again so the gallery drops them. A run that changes nothing doesn't publish
(JIN-482; `docs/BATCH_JOBS.md` lists the cases that still publish).

**Known limit (JIN-468):** publish never removes old files from the live site. A page or post you delete
leaves the menu, the sitemap and the lists, but its old URL (`/<path>/`, `/posts/<slug>/`) keeps serving
the last published HTML until the platform fix lands. So **don't rename or remove a page or post after its
first publish**; if one must go, tell Capper.

**`home_page`:** avoid it. Once another page is home, `_home` gets a permanent public path (e.g. `/home/`)
that stays even after `home_page` is cleared. Put the home content on `_home` instead.

**Before anything is sent** the script checks the file locally (the rules above, the field limits, and the
API's own block, chrome, menu, style and SEO validators), so `--offline` catches what the API would reject.
On a site that doesn't exist yet the `allowed_blocks` check runs right after the site is created; if it
fails, the run stops with an empty draft site, and the next run continues from there.

## Copy rules (plan rev 2)

- Fictional brands only: no real people, businesses or logos (search each invented name). `example.com`
  addresses only.
- No pricing or "free" claims about 9host (a fictional brand's own pricing is fine). No AWS-region or
  British Columbia claims. No ads, tracking or scripts.
- Embeds: YouTube/Vimeo only once the manager has Adam's pick for that site; Google Maps for any public
  location is fine (`{"type": "Embed", "props": {"provider": "google_maps", "embed_id": "Main Street, Springfield", "title": "Map"}}`).
