# Icons

Two closed icon sets, both shipped as Python SVG constants and rendered by the compiler. Tenants store
a key (and, for social links, a URL); they never supply SVG. Both sets are exported to JSON for the
editor's React mirror, and pytest fails if the JSON drifts.

| Set | Count | Python source | Frontend copy | Export script | Used by |
|---|---|---|---|---|---|
| Feature icons | 40 | `api/templates/feature_icons.py` | `frontend/src/editor/feature-icons.json` | `scripts/export_feature_icons.py` | `Features` block (`icon`) |
| Social icons | 14 networks + menu icon | `api/templates/social_icons.py` | `frontend/src/editor/social-icons.json` | `scripts/export_social_icons.py` | footer `social` layout, `SocialLinks` and `Team` blocks; `MENU_ICON` for the header menu toggle |

**Only ever add keys.** Removing or renaming one makes every stored block or footer that uses it
invalid: the block is skipped at compile and rejected on its next save.

## Feature icons (T-50)

`api/templates/feature_icons.py` ships a closed set of 40 inline SVG icons for the `Features` block.
(The T-51 `SocialLinks` and `Team` blocks use the social-network icons in `api/templates/social_icons.py`,
ADR-0004 §3.3.) Tenants choose a key; they never supply SVG. The SVG markup is a Python
constant rendered by the compiler, with `aria-hidden="true" focusable="false"` (the item title carries
the meaning) and `stroke="currentColor"`, so the icon takes the text colour.

- **Source:** [Lucide](https://lucide.dev) v0.577.0 (the `lucide-react` version already in
  `frontend/package-lock.json`), copied element for element from each icon's node list.
- **Licence:** ISC, with portions under MIT from Feather (full text below). Both allow copying and
  modification with the notice kept; this file is that notice.
- **Changing the set:** edit `_ICONS` in `feature_icons.py`, add the row below, then run
  `python3 scripts/export_feature_icons.py` (pytest fails if `frontend/src/editor/feature-icons.json`
  is stale). Only ever **add** keys. Removing or renaming one makes every stored block that uses it
  invalid, so that block is skipped at compile and rejected on its next save.

| Key | Label | Lucide icon |
|---|---|---|
| `check` | Check | `check` |
| `star` | Star | `star` |
| `heart` | Heart | `heart` |
| `zap` | Lightning | `zap` |
| `shield` | Shield | `shield-check` |
| `lock` | Lock | `lock` |
| `clock` | Clock | `clock` |
| `calendar` | Calendar | `calendar` |
| `location` | Location | `map-pin` |
| `phone` | Phone | `phone` |
| `mail` | Mail | `mail` |
| `chat` | Chat | `message-circle` |
| `users` | People | `users` |
| `award` | Award | `award` |
| `target` | Target | `target` |
| `growth` | Growth | `trending-up` |
| `chart` | Chart | `chart-column` |
| `dollar` | Dollar | `dollar-sign` |
| `card` | Credit card | `credit-card` |
| `cart` | Cart | `shopping-cart` |
| `truck` | Delivery | `truck` |
| `package` | Package | `package` |
| `gift` | Gift | `gift` |
| `globe` | Globe | `globe` |
| `home` | Home | `house` |
| `briefcase` | Briefcase | `briefcase` |
| `wrench` | Tools | `wrench` |
| `settings` | Settings | `settings` |
| `code` | Code | `code` |
| `cloud` | Cloud | `cloud` |
| `phone-mobile` | Mobile | `smartphone` |
| `camera` | Camera | `camera` |
| `music` | Music | `music` |
| `coffee` | Coffee | `coffee` |
| `leaf` | Leaf | `leaf` |
| `sparkles` | Sparkles | `sparkles` |
| `rocket` | Rocket | `rocket` |
| `lightbulb` | Idea | `lightbulb` |
| `thumbs-up` | Thumbs up | `thumbs-up` |
| `book` | Book | `book-open` |

## Social icons (T-43, T-51)

`SOCIAL_NETWORKS` (ADR-0004 §3.3) is the closed list of networks for the chrome v2 `social` footer and
the `SocialLinks` and `Team` blocks. Each icon is one 24×24 path, `fill="currentColor"`,
`aria-hidden="true" focusable="false"`; the accessible name comes from the link (`aria-label` with the
network name, or a visible label). A link must be `https://` for every network except `email`, which
must be `mailto:`; each network at most once per list.

| Key | Name | Source |
|---|---|---|
| `facebook` | Facebook | Simple Icons v16.40.0 |
| `instagram` | Instagram | Simple Icons v16.40.0 |
| `x` | X | Simple Icons v16.40.0 |
| `threads` | Threads | Simple Icons v16.40.0 |
| `bluesky` | Bluesky | Simple Icons v16.40.0 |
| `mastodon` | Mastodon | Simple Icons v16.40.0 |
| `linkedin` | LinkedIn | Simple Icons v13.21.0 (dropped from later releases) |
| `youtube` | YouTube | Simple Icons v16.40.0 |
| `tiktok` | TikTok | Simple Icons v16.40.0 |
| `github` | GitHub | Simple Icons v16.40.0 |
| `spotify` | Spotify | Simple Icons v16.40.0 |
| `soundcloud` | SoundCloud | Simple Icons v16.40.0 |
| `bandcamp` | Bandcamp | Simple Icons v16.40.0 |
| `email` | Email | original to 9host |
| `MENU_ICON` | (header menu toggle) | original to 9host |

- **Licence:** [Simple Icons](https://simpleicons.org) paths are CC0 1.0 (public domain); the
  original 9host glyphs are CC0 too. No notice is required. Brand marks remain their owners'
  trademarks and are used only to link to the tenant's own profile.
- **Changing the set:** edit `_ICONS` (and `SOCIAL_NETWORKS`, appending) in `social_icons.py`, run
  `python3 scripts/export_social_icons.py` (`tests/test_social_icons.py` checks the drift), and add
  the row above.

## Lucide licence

```text
ISC License

Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2026 as part of Feather (MIT). All other copyright (c) for Lucide are held by Lucide Contributors 2026.

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

---

The MIT License (MIT) (for portions derived from Feather)

Copyright (c) 2013-2026 Cole Bemis

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
