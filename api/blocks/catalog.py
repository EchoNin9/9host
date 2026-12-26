"""Block catalog v1, validate_doc and render_doc (ADR-0003 §1-4).

Every text prop is escaped, richtext goes through sanitize_html (unchanged allowlist), media
resolves only against snapshot media, links only via link_href. Pure: no I/O, env or clock.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Callable, Mapping
from urllib.parse import quote

from html_sanitizer import sanitize_html
from templates.base_layout import escape_html, legacy_content_html, media_url, rewrite_body_media_urls
from templates.feature_icons import FEATURE_ICON_KEYS, FEATURE_ICONS
from templates.social_icons import NETWORK_NAMES, SOCIAL_ICONS, SOCIAL_NETWORKS

from .core import (
    DocValidationError, RenderContext, Validator, _external_ok, anchor, boolean, bounded_richtext, enum, flag,
    gallery_media, integer, link, list_of, media, media_src, obj, required, resolve_href, rewrite_internal_hrefs,
    richtext, text,
)

SCHEMA_VERSION = 1
MAX_DEPTH = 3
MAX_BLOCKS = 200
MAX_DOC_BYTES = 256 * 1024
SLOTS = ("col_0", "col_1", "col_2")


# --- common section props (ADR-0004 §5) ------------------------------------------------------
# One optional ``section`` prop on every block, handled here once (not per BlockSpec). Closed
# enums only (first value = default) plus a ``media`` reference; Python renders the classes.

SECTION_FIELDS: dict[str, tuple[str, ...]] = {
    "bg": ("none", "tint", "brand", "image"),
    "overlay": ("dark", "light", "none"),
    "width": ("default", "narrow", "wide", "full"),
    "padding": ("default", "sm", "md", "lg", "xl"),
    "align": ("default", "left", "center", "right"),
}
# Per-section fonts (ADR-0004 §5.1 amendment, T-62): font-catalogue keys with the right role. Like
# ``bg_image`` they are not in SECTION_FIELDS, so normalization keeps them when set and drops null.
SECTION_FONT_FIELDS: dict[str, str] = {"heading_font": "heading", "body_font": "body"}  # field -> role


def _section_font(role: str) -> Validator:
    def v(value, path):
        if value is None:
            return None
        from fonts.catalog import validate_font_key  # lazy: fonts.catalog imports blocks.core

        return validate_font_key(value, role, path)
    return v


_section_obj = obj({
    "bg": enum(*SECTION_FIELDS["bg"]),
    "bg_image": media,
    "overlay": enum(*SECTION_FIELDS["overlay"]),
    "width": enum(*SECTION_FIELDS["width"]),
    "padding": enum(*SECTION_FIELDS["padding"]),
    "align": enum(*SECTION_FIELDS["align"]),
    **{field: _section_font(role) for field, role in SECTION_FONT_FIELDS.items()},
})


def validate_section(value, path: str = "section") -> dict | None:
    """Validate and normalize a ``section`` prop. Returns None for "no section".

    Normalized form (ADR-0004 §5.1): ``bg_image`` / ``overlay`` are dropped unless ``bg`` is
    ``image``, then every default value is dropped; an empty result (or ``null``) is None, so a
    stored doc has exactly one form of "no section": no key. ``heading_font`` / ``body_font`` (T-62)
    are kept when set (a font-only section is present) and dropped when ``null``.
    """
    out = _section_obj(value, path)
    if out is None:
        return None
    if out["bg"] == "image":
        if not out["bg_image"]:
            raise DocValidationError(f"{path}.bg_image", "required for image background")
    else:
        out["bg_image"] = out["overlay"] = None
    norm = {k: v for k, v in out.items()
            if v is not None and (k not in SECTION_FIELDS or v != SECTION_FIELDS[k][0])}
    return norm or None


def _section_wrap(html: str, section: Mapping, rctx: RenderContext, depth: int) -> str | None:
    """Wrap block HTML in the §5.2 section markup. ``width`` is coerced to default inside Columns
    (depth > 1); an image that doesn't resolve against snapshot media renders as ``bg = none``.
    Section fonts add ``b-section--hf-{key}`` / ``b-section--bf-{key}`` after the align class (T-62).
    Returns None (no wrapper) when nothing non-default is left."""
    bg, img = section.get("bg", "none"), ""
    if bg == "image":
        src, _ = media_src(section.get("bg_image"), rctx)
        if src:
            img = f'<img class="b-section__bg" src="{escape_html(src)}" alt="" loading="lazy">'
        else:
            bg = "none"
    classes = []
    if bg != "none":
        classes.append(f"b-section--bg-{bg}")
    if bg == "image":
        classes.append(f"b-section--overlay-{section.get('overlay', 'dark')}")
    for key, prefix in (("width", "w"), ("padding", "pad"), ("align", "align")):
        if key == "width" and depth > 1:
            continue
        if section.get(key, "default") != "default":
            classes.append(f"b-section--{prefix}-{section[key]}")
    for key, prefix in (("heading_font", "hf"), ("body_font", "bf")):
        if section.get(key):  # validated catalogue key, ^[a-z0-9-]{2,40}$: safe in a class name
            classes.append(f"b-section--{prefix}-{section[key]}")
    if not classes:
        return None
    return (f'<div class="b-section {" ".join(classes)}">{img}'
            f'<div class="b-section__inner">{html}</div></div>')


@dataclass(frozen=True)
class BlockSpec:
    fields: dict[str, Validator]
    render_fn: Callable[[dict, RenderContext], str]
    post: Callable[[dict, str], dict] | None = None  # cross-prop checks / normalization
    slots: tuple[str, ...] = ()                      # child-block lists (validated by validate_doc)
    css: Callable[[dict], tuple[str, ...]] = lambda p: ()  # CSS modules used (ADR-0004 §5.4)

    def validate(self, props, path: str = "props") -> dict:
        """Validate and normalize non-slot props (unknown props rejected). The common ``section``
        prop is accepted on every block and normalized by validate_section (absent if default)."""
        if not isinstance(props, dict):
            raise DocValidationError(path, "must be an object")
        for key in props:
            if key not in ("id", "section") and key not in self.fields and key not in self.slots:
                raise DocValidationError(f"{path}.{key}", "unknown prop")
        out = {"id": _id(props.get("id"), f"{path}.id")}
        out.update({k: v(props.get(k), f"{path}.{k}") for k, v in self.fields.items()})
        out = self.post(out, path) if self.post else out
        section = validate_section(props.get("section"), f"{path}.section")
        if section:
            out["section"] = section
        return out

    def render(self, props: dict, rctx: RenderContext) -> str:
        return self.render_fn(props, rctx)


_id = text(64)
_cta = obj({"label": text(100), "link": link})


def _h(cls: str, value: str) -> str:
    return f'<h2 class="{cls}">{escape_html(value)}</h2>' if value else ""


def _img(ref, rctx, cls, alt=None) -> str:
    src, row = media_src(ref, rctx)
    if not src:
        return ""
    alt = alt if alt else row.get("caption", "")
    return f'<img class="{cls}" src="{escape_html(src)}" alt="{escape_html(alt)}">'


# --- renderers -------------------------------------------------------------------------------

# T-53 variants (ADR-0004 §0/§6): every variant prop is a closed enum, boolean or bounded integer
# whose default renders today's markup exactly: no modifier class, no wrapper, no CSS module.
# Modifier classes come after the existing ones, in the order the props are listed in the spec.

def _hero(p, rctx):
    # Split needs a resolved image (otherwise today's stacked markup). The brief's background image
    # and overlay are the common ``section`` prop (bg: image), not a second mechanism here.
    sub = f'<p class="b-hero__subheading">{escape_html(p["subheading"])}</p>' if p["subheading"] else ""
    cta, cta2 = p["cta"] or {}, p["cta2"] or {}
    img = _img(p["image"], rctx, "b-hero__image")
    body = (f'{_h("b-hero__heading", p["heading"])}{sub}'
            f'{anchor(cta.get("link"), cta.get("label"), rctx, "b-button b-hero__cta")}'
            f'{anchor(cta2.get("link"), cta2.get("label"), rctx, "b-button b-button--alt b-hero__cta")}')
    mods = ""
    if p["layout"] != "stacked" and img:
        mods += f" b-hero--{p['layout']}"
        body = f'<div class="b-hero__body">{body}</div>'
    if p["height"] != "auto":
        mods += f" b-hero--h-{p['height']}"
    return f'<section class="b-hero b-hero--{p["align"]}{mods}">{img}{body}</section>'


def _hero_css(p):
    used = (p["layout"] != "stacked" or p["height"] != "auto" or p["align"] not in ("center", "left")
            or p["cta2"] is not None)
    return ("hero-variants",) if used else ()


def _richtext_post(p, path):
    # SEC-19: legacy blocks too — the admin editor canvas renders doc HTML same-origin, and the
    # legacy compile re-sanitizes at render, so output is unchanged (sanitize is idempotent).
    p["html"] = sanitize_html(p["html"])
    return p


def _richtext(p, rctx):
    if p["legacy"]:
        # The raw-HTML block: exactly TemplateRenderer.render_page's legacy body (byte-identical).
        return legacy_content_html(p["html"], rctx.tenant_slug, rctx.site_id, rctx.media_base)
    body = rewrite_body_media_urls(p["html"], rctx.tenant_slug, rctx.site_id, rctx.media_base)
    return f'<div class="b-richtext content">{rewrite_internal_hrefs(sanitize_html(body), rctx.base_path)}</div>'


def _image(p, rctx):
    img = _img(p["image"], rctx, "b-image__img", p["alt"])
    if not img:
        return ""
    cap = f'<figcaption>{escape_html(p["caption"])}</figcaption>' if p["caption"] else ""
    return f'<figure class="b-image b-image--{p["size"]}">{img}{cap}</figure>'


def _gallery_fig(ref, rctx, captions: bool) -> str:
    img = _img(ref, rctx, "b-gallery__img")
    if not img:
        return ""
    cap = ""
    if captions and (caption := media_src(ref, rctx)[1].get("caption")):
        cap = f"<figcaption>{escape_html(caption)}</figcaption>"
    return f"<figure>{img}{cap}</figure>"


def _gallery(p, rctx):
    # source=all skips media left out of the gallery (JIN-550); an explicit ``items`` list renders as picked.
    refs = [{"media_id": m["id"]} for m in gallery_media(rctx.media)] if p["source"] == "all" else p["items"]
    figs = "".join(_gallery_fig(r, rctx, p["captions"]) for r in refs)
    mods = (" b-gallery--masonry" if p["layout"] != "grid" else "") + (
        f" b-gallery--aspect-{p['aspect']}" if p["aspect"] != "auto" else "")
    return f'<div class="b-gallery b-gallery--{p["columns"]}{mods}">{figs}</div>' if figs else ""


def _gallery_post(p, path):
    if p["layout"] == "masonry":
        p["aspect"] = "auto"  # masonry keeps each image's own ratio
    return p


def _gallery_css(p):
    used = p["columns"] == 5 or p["layout"] != "grid" or p["captions"] or p["aspect"] != "auto"
    return ("gallery-variants",) if used else ()


def _columns(p, rctx, depth=1, budget=None, features=None, fonts=None):
    budget = [MAX_BLOCKS] if budget is None else budget
    features = set() if features is None else features
    fonts = set() if fonts is None else fonts
    cols = "".join(f'<div class="b-columns__col">{_render_list(p.get(s), rctx, depth + 1, budget, features, fonts)}'
                   '</div>' for s in SLOTS[: p["count"]])
    return f'<div class="b-columns b-columns--{p["count"]}">{cols}</div>'


def _cta_block(p, rctx):
    txt = f'<p class="b-cta__text">{escape_html(p["text"])}</p>' if p["text"] else ""
    btn = p["button"] or {}
    head = f'{_h("b-cta__heading", p["heading"])}{txt}'
    mods = ""
    if p["layout"] != "centered":
        mods += f" b-cta--{p['layout']}"
        if p["layout"] == "split":
            head = f'<div class="b-cta__body">{head}</div>'
    if p["tone"] != "default":
        mods += f" b-cta--tone-{p['tone']}"
    return (f'<section class="b-cta b-cta--{p["variant"]}{mods}">{head}'
            f'{anchor(btn.get("link"), btn.get("label"), rctx, "b-button")}</section>')


def _cta_css(p):
    return ("cta-variants",) if p["layout"] != "centered" or p["tone"] != "default" else ()


# PostList / EventList: ``display: cards`` lays the same <ul>/<li> markup out as a grid of cards,
# ``per_row`` columns (normalized to its default unless cards). The item limit is the existing ``count``.
_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _list_mods(block: str, p) -> str:
    return f" b-{block}--cards b-{block}--cols-{p['per_row']}" if p["display"] == "cards" else ""


def _list_post(p, path):
    if p["display"] != "cards":
        p["per_row"] = 3
    return p


def _post_image(x, rctx) -> str:
    # The post's featured image, only when it is one of this site's snapshot media (never a raw URL).
    key = x.get("featured_image_s3_key")
    if not key or not any(m.get("s3_key") == key for m in rctx.media.values()):
        return ""
    return f'<img class="b-postlist__image" src="{escape_html(media_url(key, rctx.media_base))}" alt="" loading="lazy">'


def _post_date(x) -> str:
    m = _DATE_RE.match(str(x.get("date") or x.get("published_at") or x.get("created_at") or ""))
    return f'<time class="b-postlist__date" datetime="{m.group(1)}">{m.group(1)}</time>' if m else ""


def _post_list(p, rctx):
    posts = sorted(rctx.posts, key=lambda x: str(x.get("published_at") or x.get("created_at") or ""),
                   reverse=True)[: p["count"]]
    base = rctx.base_path.rstrip("/")
    items = "".join(
        "<li>" + (_post_image(x, rctx) if p["show_image"] else "")
        + f'<a href="{base}/posts/{escape_html(x["slug"])}/">{escape_html(x.get("title") or x["slug"])}</a>'
        + (_post_date(x) if p["show_date"] else "")
        + (f'<p class="b-postlist__excerpt">{escape_html(x["excerpt"])}</p>'
           if p["show_excerpt"] and x.get("excerpt") else "")
        + "</li>"
        for x in posts
    )
    body = f'<ul class="b-postlist__list">{items}</ul>' if items else '<p class="b-postlist__empty">No posts yet.</p>'
    return (f'<section class="b-postlist{_list_mods("postlist", p)}">'
            f'{_h("b-postlist__heading", p["heading"])}{body}</section>')


def _post_list_css(p):
    return ("list-variants",) if p["display"] != "list" or p["show_image"] or p["show_date"] else ()


def _event_list(p, rctx):
    # Pure: no clock. Events sorted by their date string, first N (handler filters past events if needed).
    events = sorted(rctx.events, key=lambda e: str(e.get("event_date") or ""))[: p["count"]]
    items = "".join(
        f'<li><strong>{escape_html(e.get("title", ""))}</strong>'
        + (f' <span class="b-eventlist__date">{escape_html(e.get("event_date", ""))}</span>' if p["show_date"] else "")
        + (f' <span class="b-eventlist__venue">{escape_html(e["venue"])}</span>'
           if p["show_venue"] and e.get("venue") else "")
        + "</li>"
        for e in events
    )
    body = f'<ul class="b-eventlist__list">{items}</ul>' if items else '<p class="b-eventlist__empty">No events yet.</p>'
    return (f'<section class="b-eventlist{_list_mods("eventlist", p)}">'
            f'{_h("b-eventlist__heading", p["heading"])}{body}</section>')


def _event_list_css(p):
    return ("list-variants",) if p["display"] != "list" else ()


def _link_list(p, rctx):
    items = "".join(f"<li>{a}</li>" for it in p["items"]
                    if (a := anchor(it["link"], it["label"], rctx, "b-linklist__link")))
    if not items:
        return ""
    return f'<nav class="b-linklist">{_h("b-linklist__heading", p["heading"])}<ul>{items}</ul></nav>'


# Embed: provider allowlist; the iframe is a fixed Python template, never user HTML or URLs.
_EMBED_PATTERNS = {
    "youtube": r"[A-Za-z0-9_-]{11}",
    "vimeo": r"[0-9]{1,12}",
    "google_maps": r"[^\x00-\x1f\x7f<>\"`\\]{1,200}",
}
_EMBED_URLS = {
    "youtube": "https://www.youtube-nocookie.com/embed/{}",
    "vimeo": "https://player.vimeo.com/video/{}",
    "google_maps": "https://www.google.com/maps?q={}&output=embed",
}


def _embed_post(p, path):
    if not re.fullmatch(_EMBED_PATTERNS[p["provider"]], p["embed_id"]):
        raise DocValidationError(f"{path}.embed_id", f"invalid {p['provider']} id")
    return p


def _embed(p, rctx):
    src = _EMBED_URLS[p["provider"]].format(quote(p["embed_id"], safe=""))
    title = escape_html(p["title"] or p["provider"].replace("_", " ").title())
    return (f'<div class="b-embed b-embed--{p["provider"]}"><iframe class="b-embed__frame" src="{escape_html(src)}" '
            f'title="{title}" loading="lazy" referrerpolicy="strict-origin-when-cross-origin" '
            f'sandbox="allow-scripts allow-same-origin allow-presentation allow-popups" allowfullscreen>'
            f'</iframe></div>')


# --- T-50: new blocks A ------------------------------------------------------------------------
# Content blocks for small-business sites. Same rules as above: every text prop escaped, rich text
# only through sanitize_html, links only through link/anchor, media only through media_src, icons
# from the closed FEATURE_ICON_KEYS enum. Each block always declares its own CSS module (the block
# is new, so no existing site uses it and style.css only grows for sites that add one). Item titles
# are <h3> under a block <h2>, or <h2> when the block has no heading, so heading levels never skip.

def _sub_h(heading: str) -> str:
    return "h3" if heading.strip() else "h2"


def _heading_html(cls: str, value: str) -> str:
    """The block heading. Unlike the frozen ``_h`` (existing blocks keep their output), a heading of
    only whitespace counts as absent, so it never renders an empty <h2> or pushes items to <h3>."""
    return _h(cls, value) if value.strip() else ""


_TAG_RE = re.compile(r"<[^>]*>")


def _has_content(html: str) -> bool:
    """Sanitized rich text with visible text or an image (``<p> </p>`` or ``<p>&nbsp;</p>`` has none)."""
    if "<img" in html:
        return True
    return bool(_TAG_RE.sub("", html).replace("&nbsp;", "").replace("\xa0", "").strip())


def _rich(html: str, rctx) -> str:
    """Rich text inside a T-50 block: exactly the RichText block's render path."""
    body = rewrite_body_media_urls(html, rctx.tenant_slug, rctx.site_id, rctx.media_base)
    return rewrite_internal_hrefs(sanitize_html(body), rctx.base_path)


def _p(cls: str, value: str) -> str:
    return f'<p class="{cls}">{escape_html(value)}</p>' if value else ""


_feature_item = obj({"icon": enum("none", *FEATURE_ICON_KEYS), "title": required(text(100)), "text": text(500),
                     "link": link, "link_label": text(60)}, nullable=False)


def _features(p, rctx):
    h = _sub_h(p["heading"])
    items = []
    for it in p["items"]:
        icon = (f'<span class="b-features__icon">{FEATURE_ICONS[it["icon"]]}</span>'
                if it["icon"] != "none" else "")
        items.append(f'<li class="b-features__item">{icon}'
                     f'<{h} class="b-features__title">{escape_html(it["title"])}</{h}>'
                     f'{_p("b-features__text", it["text"])}'
                     f'{anchor(it["link"], it["link_label"], rctx, "b-features__link")}</li>')
    return (f'<section class="b-features b-features--cols-{p["columns"]}">'
            f'{_heading_html("b-features__heading", p["heading"])}{_p("b-features__intro", p["intro"])}'
            f'<ul class="b-features__list">{"".join(items)}</ul></section>')


_testimonial = obj({"quote": required(text(1000)), "name": required(text(100)), "role": text(150),
                    "avatar": media}, nullable=False)


def _avatar(ref, rctx) -> str:
    # Decorative (alt=""): the person's name is right next to it.
    src, _ = media_src(ref, rctx)
    return f'<img class="b-testimonials__avatar" src="{escape_html(src)}" alt="" loading="lazy">' if src else ""


def _testimonials(p, rctx):
    items = []
    for it in p["items"]:
        avatar = _avatar(it["avatar"], rctx)
        role = (f'<span class="b-testimonials__role">{escape_html(it["role"])}</span>' if it["role"] else "")
        items.append(f'<li class="b-testimonials__item"><figure class="b-testimonials__figure">'
                     f'<blockquote class="b-testimonials__quote"><p>{escape_html(it["quote"])}</p></blockquote>'
                     f'<figcaption class="b-testimonials__cite">{avatar}'
                     f'<span class="b-testimonials__name">{escape_html(it["name"])}</span>{role}'
                     f'</figcaption></figure></li>')
    return (f'<section class="b-testimonials b-testimonials--{p["layout"]}">'
            f'{_heading_html("b-testimonials__heading", p["heading"])}'
            f'<ul class="b-testimonials__list">{"".join(items)}</ul></section>')


_plan = obj({"name": required(text(80)), "price": required(text(40)), "period": text(40),
             "features": list_of(text(150), 20), "button": _cta, "highlighted": boolean}, nullable=False)


def _pricing(p, rctx):
    h = _sub_h(p["heading"])
    plans = []
    for it in p["plans"]:
        period = (f' <span class="b-pricing__period">{escape_html(it["period"])}</span>' if it["period"] else "")
        feats = "".join(f"<li>{escape_html(f)}</li>" for f in it["features"] if f.strip())
        btn = it["button"] or {}
        mod = " b-pricing__plan--highlighted" if it["highlighted"] else ""
        plans.append(f'<li class="b-pricing__plan{mod}">'
                     f'<{h} class="b-pricing__name">{escape_html(it["name"])}</{h}>'
                     f'<p class="b-pricing__price"><span class="b-pricing__amount">{escape_html(it["price"])}</span>'
                     f'{period}</p>'
                     + (f'<ul class="b-pricing__features">{feats}</ul>' if feats else "")
                     + f'{anchor(btn.get("link"), btn.get("label"), rctx, "b-button b-pricing__cta")}</li>')
    return (f'<section class="b-pricing b-pricing--n-{len(p["plans"])}">{_heading_html("b-pricing__heading", p["heading"])}'
            f'<ul class="b-pricing__plans">{"".join(plans)}</ul></section>')


_faq_item = obj({"question": required(text(300)), "answer": bounded_richtext(5000)}, nullable=False)


def _faq_post(p, path):
    for it in p["items"]:  # sanitized on save (as RichText) and again on render
        it["answer"] = sanitize_html(it["answer"])
    return p


def _faq(p, rctx):
    # <details>/<summary>: native disclosure, keyboard operable (Tab to the summary, Enter/Space),
    # no JavaScript. Each answer is the RichText render path.
    items = "".join(f'<details class="b-faq__item"><summary class="b-faq__question">{escape_html(it["question"])}'
                    '</summary>'
                    + (f'<div class="b-faq__answer content">{answer}</div>'
                       if _has_content(answer := _rich(it["answer"], rctx)) else "")
                    + '</details>'
                    for it in p["items"])
    return f'<section class="b-faq">{_heading_html("b-faq__heading", p["heading"])}<div class="b-faq__list">{items}</div></section>'


_stat = obj({"value": required(text(20)), "label": required(text(100))}, nullable=False)


def _stats(p, rctx):
    # <dl>: label (dt) and value (dd) pairs; CSS shows the value first.
    items = "".join(f'<div class="b-stats__item"><dt class="b-stats__label">{escape_html(it["label"])}</dt>'
                    f'<dd class="b-stats__value">{escape_html(it["value"])}</dd></div>' for it in p["items"])
    return (f'<section class="b-stats">{_heading_html("b-stats__heading", p["heading"])}'
            f'<dl class="b-stats__list">{items}</dl></section>')


def _image_text_post(p, path):
    p["html"] = sanitize_html(p["html"])
    return p


def _image_text(p, rctx):
    img = _img(p["image"], rctx, "b-imagetext__img", p["alt"])
    media_html = f'<div class="b-imagetext__media">{img}</div>' if img else ""
    btn = p["button"] or {}
    text = _rich(p["html"], rctx)
    text_html = f'<div class="b-imagetext__text content">{text}</div>' if _has_content(text) else ""
    body = (f'{_heading_html("b-imagetext__heading", p["heading"])}{text_html}'
            f'{anchor(btn.get("link"), btn.get("label"), rctx, "b-button b-imagetext__cta")}')
    return (f'<section class="b-imagetext b-imagetext--{p["side"]} b-imagetext--valign-{p["valign"]}">'
            f'{media_html}<div class="b-imagetext__body">{body}</div></section>')


# --- T-51: new blocks B ------------------------------------------------------------------------
# Same rules as T-50: every text prop escaped, links only through link / anchor / resolve_href,
# media only through media_src, one CSS module per block. Social networks are the closed
# SOCIAL_NETWORKS enum; their SVG icons ship in Python (templates/social_icons.py, shared with the
# chrome v2 footer) and tenants only ever store a network key and a URL.

def _lazy_img(ref, rctx, cls: str, alt: str) -> str:
    src, _ = media_src(ref, rctx)
    return f'<img class="{cls}" src="{escape_html(src)}" alt="{escape_html(alt)}" loading="lazy">' if src else ""


def _link_wrap(link, rctx, cls: str, inner: str) -> str:
    """``inner`` inside an <a> when ``link`` resolves against the snapshot, else ``inner`` alone."""
    href = resolve_href(link, rctx)
    if not href:
        return inner
    extra = ' target="_blank" rel="noopener noreferrer"' if link.get("new_tab") else ""
    return f'<a class="{cls}" href="{escape_html(href)}"{extra}>{inner}</a>'


_social_fields = obj({"network": text(20), "url": required(text(2048))}, nullable=False)


def _social_link(value, path):
    """``{network, url}``: network from SOCIAL_NETWORKS; url passes the link validator's external rules
    and, as in the chrome v2 footer, must be ``mailto:`` for email and ``https://`` for every other network."""
    out = _social_fields(value, path)
    if not out["network"]:
        raise DocValidationError(f"{path}.network", "required")
    if out["network"] not in SOCIAL_NETWORKS:
        raise DocValidationError(f"{path}.network", f"must be one of {', '.join(SOCIAL_NETWORKS)}")
    scheme = "mailto:" if out["network"] == "email" else "https://"  # the footer rule (site_chrome._social)
    if not out["url"].lower().startswith(scheme) or not _external_ok(out["url"]):
        raise DocValidationError(f"{path}.url", f"must be a valid {scheme} URL")
    return out


def _social_list(max_items: int, min_items: int = 0) -> Validator:
    """A list of social links, each network at most once (as the chrome v2 footer)."""
    inner = list_of(_social_link, max_items, min_items)

    def v(value, path):
        out, seen = inner(value, path), set()
        for i, it in enumerate(out):
            if it["network"] in seen:
                raise DocValidationError(f"{path}[{i}].network", "each network at most once")
            seen.add(it["network"])
        return out
    return v


_member = obj({"photo": media, "name": required(text(100)), "role": text(150), "bio": text(500),
               "links": _social_list(4)}, nullable=False)


def _team(p, rctx):
    h = _sub_h(p["heading"])
    members = []
    for m in p["members"]:
        # Decorative photo (alt=""): the member's name is the next element.
        photo = _lazy_img(m["photo"], rctx, "b-team__photo", "")
        links = "".join(
            f'<li><a class="b-team__social-link" href="{escape_html(it["url"])}" '
            f'aria-label="{escape_html(NETWORK_NAMES[it["network"]] + ": " + m["name"])}">'
            f'{SOCIAL_ICONS[it["network"]]}</a></li>'
            for it in m["links"])
        members.append(f'<li class="b-team__member">{photo}'
                       f'<{h} class="b-team__name">{escape_html(m["name"])}</{h}>'
                       f'{_p("b-team__role", m["role"])}{_p("b-team__bio", m["bio"])}'
                       + (f'<ul class="b-team__social">{links}</ul>' if links else "") + "</li>")
    return (f'<section class="b-team">{_heading_html("b-team__heading", p["heading"])}'
            f'<ul class="b-team__list">{"".join(members)}</ul></section>')


_logo = obj({"image": required(media), "alt": required(text(200)), "link": link}, nullable=False)


def _logo_row(p, rctx):
    # A logo is content (the organisation's name), so its alt text is required; a linked logo's alt
    # is the link's accessible name. Logos whose media does not resolve are dropped.
    items = "".join(f'<li class="b-logos__item">{_link_wrap(it["link"], rctx, "b-logos__link", img)}</li>'
                    for it in p["logos"] if (img := _lazy_img(it["image"], rctx, "b-logos__img", it["alt"])))
    if not items:
        return ""
    mod = " b-logos--greyscale" if p["greyscale"] else ""
    return (f'<section class="b-logos{mod}">{_heading_html("b-logos__heading", p["heading"])}'
            f'<ul class="b-logos__list">{items}</ul></section>')


def _social_links(p, rctx):
    labels = p["style"] == "icons_labels"
    items = []
    for it in p["links"]:
        name = escape_html(NETWORK_NAMES[it["network"]])
        if labels:
            inner, aria = f'{SOCIAL_ICONS[it["network"]]}<span class="b-social__label">{name}</span>', ""
        else:
            inner, aria = SOCIAL_ICONS[it["network"]], f' aria-label="{name}"'
        items.append(f'<li><a class="b-social__link" href="{escape_html(it["url"])}"{aria}>{inner}</a></li>')
    return f'<div class="b-social b-social--{p["style"]}"><ul class="b-social__list">{"".join(items)}</ul></div>'


BUTTON_STYLES = ("primary", "secondary", "outline")
_group_button = obj({"label": required(text(100)), "link": required(link), "style": enum(*BUTTON_STYLES)},
                    nullable=False)


def _button_group(p, rctx):
    # primary is the site's own .b-button (site style buttons apply); secondary and outline are
    # modifiers from the button-group module. Buttons whose link does not resolve are dropped.
    btns = "".join(anchor(b["link"], b["label"], rctx, "b-button b-buttons__button"
                          + (f" b-buttons__button--{b['style']}" if b["style"] != "primary" else ""))
                   for b in p["buttons"])
    if not btns:
        return ""
    mod = f" b-buttons--{p['align']}" if p["align"] != "default" else ""
    return f'<div class="b-buttons{mod}">{btns}</div>'


_card = obj({"image": media, "alt": text(300), "title": required(text(150)), "text": text(1000), "link": link,
             "link_label": text(60)}, nullable=False)


def _card_grid(p, rctx):
    h = _sub_h(p["heading"])
    cards = []
    for c in p["cards"]:
        caption = (media_src(c["image"], rctx)[1] or {}).get("caption", "")
        img = _lazy_img(c["image"], rctx, "b-cards__img", c["alt"] or caption)  # alt falls back as ImageText
        title, link_html = escape_html(c["title"]), ""
        if c["link_label"].strip():
            link_html = anchor(c["link"], c["link_label"], rctx, "b-cards__link")
        else:  # no label: the title itself is the link
            title = _link_wrap(c["link"], rctx, "b-cards__title-link", title)
        cards.append(f'<li class="b-cards__card">{img}<div class="b-cards__body">'
                     f'<{h} class="b-cards__title">{title}</{h}>{_p("b-cards__text", c["text"])}{link_html}'
                     f'</div></li>')
    return (f'<section class="b-cards b-cards--cols-{p["columns"]}">'
            f'{_heading_html("b-cards__heading", p["heading"])}<ul class="b-cards__list">{"".join(cards)}</ul>'
            f'</section>')


def _banner(p, rctx):
    # Static: no dismiss button and no JavaScript.
    btn = p["button"] or {}
    return (f'<div class="b-banner b-banner--{p["tone"]}"><p class="b-banner__text">{escape_html(p["text"])}</p>'
            f'{anchor(btn.get("link"), btn.get("label"), rctx, "b-button b-banner__button")}</div>')


BLOCKS: dict[str, BlockSpec] = {
    # Existing enums keep their order (first = default); T-53 values and props are appended (§6).
    "Hero": BlockSpec({"heading": text(200), "subheading": text(500), "image": media, "cta": _cta,
                       "align": enum("center", "left", "right"),
                       "layout": enum("stacked", "split-left", "split-right"),
                       "height": enum("auto", "medium", "tall", "full"), "cta2": _cta}, _hero, css=_hero_css),
    "RichText": BlockSpec({"html": richtext, "legacy": boolean}, _richtext, post=_richtext_post),
    "Image": BlockSpec({"image": media, "alt": text(300), "caption": text(500),
                        "size": enum("full", "medium", "small")}, _image),
    "Gallery": BlockSpec({"source": enum("selected", "all"), "items": list_of(media, 100),
                          "columns": integer(2, 5, 3), "layout": enum("grid", "masonry"), "captions": boolean,
                          "aspect": enum("auto", "square", "landscape", "portrait")},
                         _gallery, post=_gallery_post, css=_gallery_css),
    "Columns": BlockSpec({"count": integer(2, 3, 2)}, _columns, slots=SLOTS),
    "CallToAction": BlockSpec({"heading": text(200), "text": text(1000), "button": _cta,
                               "variant": enum("primary", "secondary"),
                               "layout": enum("centered", "split", "boxed"),
                               "tone": enum("default", "plain", "brand", "accent")}, _cta_block, css=_cta_css),
    "Divider": BlockSpec({}, lambda p, r: '<hr class="b-divider">'),
    "Spacer": BlockSpec({"size": enum("md", "sm", "lg")},
                        lambda p, r: f'<div class="b-spacer b-spacer--{p["size"]}" aria-hidden="true"></div>'),
    "PostList": BlockSpec({"heading": text(200), "count": integer(1, 20, 5), "display": enum("list", "cards"),
                           "per_row": integer(2, 4, 3), "show_image": boolean, "show_date": boolean,
                           "show_excerpt": flag(True)}, _post_list, post=_list_post, css=_post_list_css),
    "EventList": BlockSpec({"heading": text(200), "count": integer(1, 20, 5), "display": enum("list", "cards"),
                            "per_row": integer(2, 4, 3), "show_date": flag(True), "show_venue": flag(True)},
                           _event_list, post=_list_post, css=_event_list_css),
    "LinkList": BlockSpec({"heading": text(200),
                           "items": list_of(obj({"label": text(100), "link": link}, nullable=False), 50)}, _link_list),
    "Embed": BlockSpec({"provider": enum(*_EMBED_PATTERNS), "embed_id": text(200), "title": text(200)},
                       _embed, post=_embed_post),
    # T-50 (new blocks A). Each declares its own CSS module (templates/css_modules.py).
    "Features": BlockSpec({"heading": text(200), "intro": text(1000), "items": list_of(_feature_item, 12, 2),
                           "columns": integer(2, 4, 3)}, _features, css=lambda p: ("features",)),
    "Testimonials": BlockSpec({"heading": text(200), "items": list_of(_testimonial, 12, 1),
                               "layout": enum("grid", "single")}, _testimonials, css=lambda p: ("testimonials",)),
    "PricingTable": BlockSpec({"heading": text(200), "plans": list_of(_plan, 4, 1)}, _pricing,
                              css=lambda p: ("pricing",)),
    "FAQ": BlockSpec({"heading": text(200), "items": list_of(_faq_item, 30, 1)}, _faq, post=_faq_post,
                     css=lambda p: ("faq",)),
    "Stats": BlockSpec({"heading": text(200), "items": list_of(_stat, 6, 2)}, _stats, css=lambda p: ("stats",)),
    "ImageText": BlockSpec({"image": required(media), "alt": text(300), "heading": text(200),
                            "html": bounded_richtext(20000), "button": _cta, "side": enum("left", "right"),
                            "valign": enum("center", "top", "bottom")},
                           _image_text, post=_image_text_post, css=lambda p: ("image-text",)),
    # T-51 (new blocks B). Each declares its own CSS module (templates/css_modules.py).
    "Team": BlockSpec({"heading": text(200), "members": list_of(_member, 24, 1)}, _team, css=lambda p: ("team",)),
    "LogoRow": BlockSpec({"heading": text(200), "logos": list_of(_logo, 16, 2), "greyscale": boolean}, _logo_row,
                         css=lambda p: ("logo-row",)),
    "SocialLinks": BlockSpec({"links": _social_list(10, 1), "style": enum("icons", "icons_labels")}, _social_links,
                             css=lambda p: ("social-links",)),
    "ButtonGroup": BlockSpec({"buttons": list_of(_group_button, 4, 1),
                              "align": enum("default", "left", "center", "right")},
                             _button_group, css=lambda p: ("button-group",)),
    "CardGrid": BlockSpec({"heading": text(200), "cards": list_of(_card, 12, 1), "columns": integer(2, 4, 3)},
                          _card_grid, css=lambda p: ("card-grid",)),
    "Banner": BlockSpec({"text": required(text(300)), "button": _cta, "tone": enum("info", "brand", "accent")},
                        _banner, css=lambda p: ("banner",)),
}

# Blocks this build adds (ADR-0004 §6: new types, schema stays 1). scripts/seed_templates.py adds
# them to every platform template's allowed_blocks in a new version; V0001 keeps V1_BLOCKS.
T50_BLOCKS = ("Features", "Testimonials", "PricingTable", "FAQ", "Stats", "ImageText")
T51_BLOCKS = ("Team", "LogoRow", "SocialLinks", "ButtonGroup", "CardGrid", "Banner")
V1_BLOCKS = ("Hero", "RichText", "Image", "Gallery", "Columns", "CallToAction", "Divider", "Spacer",
             "PostList", "EventList", "LinkList", "Embed")


# --- documents -------------------------------------------------------------------------------

def load_doc(doc) -> dict:
    """Parse a stored doc (JSON string) or accept an in-process dict; strings over the cap fail."""
    if isinstance(doc, (str, bytes)):
        raw = doc.encode() if isinstance(doc, str) else doc
        if len(raw) > MAX_DOC_BYTES:
            raise DocValidationError("", "doc larger than 256 KB")
        try:
            doc = json.loads(raw)
        except ValueError:
            raise DocValidationError("", "doc is not valid JSON") from None
    if not isinstance(doc, dict):
        raise DocValidationError("", "doc must be an object")
    return doc


_root_props = obj({"title": text(200), "meta_description": text(300)}, nullable=False)


def validate_doc(doc) -> dict:
    """Strict save-time validation. Returns the normalized doc (richtext sanitized).

    Raises DocValidationError (a ValueError) with ``.path`` for unknown schema/type/prop,
    depth > 3, > 200 blocks, or > 256 KB serialized.
    """
    doc = load_doc(doc)
    if len(json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode()) > MAX_DOC_BYTES:
        raise DocValidationError("", "doc larger than 256 KB")
    for key in doc:
        if key not in ("schema", "root", "content"):
            raise DocValidationError(key, "unknown key")
    if doc.get("schema") != SCHEMA_VERSION:
        raise DocValidationError("schema", f"unsupported schema (expected {SCHEMA_VERSION})")
    root = doc.get("root") or {}
    if not isinstance(root, dict) or set(root) - {"props"}:
        raise DocValidationError("root", "root must be {props}")
    count = [0]

    def blocks(items, path, depth):
        if not isinstance(items, list):
            raise DocValidationError(path, "must be a list of blocks")
        out = []
        for i, b in enumerate(items):
            bp = f"{path}[{i}]"
            if depth > MAX_DEPTH:
                raise DocValidationError(bp, f"nesting deeper than {MAX_DEPTH}")
            count[0] += 1
            if count[0] > MAX_BLOCKS:
                raise DocValidationError(bp, f"more than {MAX_BLOCKS} blocks")
            if not isinstance(b, dict) or set(b) - {"type", "props"}:
                raise DocValidationError(bp, "block must be {type, props}")
            spec = BLOCKS.get(b.get("type"))
            if spec is None:
                raise DocValidationError(f"{bp}.type", f"unknown block type {b.get('type')!r}")
            raw = b.get("props") or {}
            props = spec.validate(raw, f"{bp}.props")
            if depth > 1 and (props.get("section") or {}).get("width"):
                raise DocValidationError(f"{bp}.props.section.width", "must be default inside Columns")
            for s in spec.slots:
                props[s] = blocks(raw.get(s) or [], f"{bp}.props.{s}", depth + 1)
            out.append({"type": b["type"], "props": props})
        return out

    return {
        "schema": SCHEMA_VERSION,
        "root": {"props": _root_props(root.get("props") or {}, "root.props")},
        "content": blocks(doc.get("content") or [], "content", 1),
    }


def _render_list(items, rctx: RenderContext, depth: int, budget: list, features: set, fonts: set) -> str:
    out = []
    for b in items if isinstance(items, list) else []:
        if depth > MAX_DEPTH or budget[0] <= 0:
            break
        spec = BLOCKS.get(b.get("type")) if isinstance(b, dict) else None
        if spec is None:
            continue  # unknown block: skipped on compile
        budget[0] -= 1
        raw = b.get("props") if isinstance(b.get("props"), dict) else {}
        try:
            props = spec.validate({k: v for k, v in raw.items() if k == "id" or k in spec.fields})
        except DocValidationError:
            continue  # invalid props: skipped (the save path rejects them)
        try:  # validated separately: an invalid section renders the block unwrapped, never hidden
            section = validate_section(raw.get("section"))
        except DocValidationError:
            section = None
        if spec.slots:
            html = _columns({**props, **{s: raw.get(s) for s in spec.slots}}, rctx, depth, budget, features, fonts)
        else:
            html = spec.render(props, rctx)
        if html:
            features.update(spec.css(props))
            if section and (wrapped := _section_wrap(html, section, rctx, depth)) is not None:
                html = wrapped
                features.add("sections")
                fonts.update((role, section[field]) for field, role in SECTION_FONT_FIELDS.items()
                             if section.get(field))
            out.append(html)
    return "\n".join(out)


def render_doc(doc, rctx: RenderContext, *, css_features: set[str] | None = None,
               section_fonts: set[tuple[str, str]] | None = None) -> str:
    """Render a block doc to main-column HTML. Lenient: unknown/invalid blocks and unknown props
    are skipped; caps (depth 3, 200 blocks, 256 KB stored JSON) still bound the work.

    ``css_features`` (optional out-parameter, ADR-0004 §5.4) collects the CSS module keys the
    rendered blocks use, e.g. ``sections`` when a block is wrapped.

    ``section_fonts`` (optional out-parameter, ADR-0004 §2.4/§5.4 amendment, T-62) collects
    ``(role, key)`` for every ``section.heading_font`` (role ``heading``) and ``section.body_font``
    (role ``body``) on a wrapper that was actually rendered, at any depth. The compiler loads those
    fonts and emits ``section_fonts_css`` for them."""
    features = set() if css_features is None else css_features
    fonts = set() if section_fonts is None else section_fonts
    try:
        doc = load_doc(doc)
    except DocValidationError:
        return ""
    return _render_list(doc.get("content"), rctx, 1, [MAX_BLOCKS], features, fonts)


def legacy_doc(body: str) -> dict:
    """A page without ``doc``: one raw-HTML RichText block (renders byte-identically to today)."""
    html = body if isinstance(body, str) else ""
    return {"schema": SCHEMA_VERSION, "root": {"props": {}},
            "content": [{"type": "RichText", "props": {"html": html, "legacy": True}}]}
