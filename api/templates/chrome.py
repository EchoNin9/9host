"""Chrome v2 header and footer markup (ADR-0004 §3.2). Pure string rendering.

``Chrome`` is the render-ready object ``compile_site`` builds once per site (``site_chrome.build_chrome``)
and passes to every ``render_*`` with the page's ``current_href``. Legacy chrome (``html_header`` /
``html_footer`` / ``nav_links``) ignores it and stays byte-identical. All text is HTML-escaped; every
class name comes from a closed enum. No inline ``style`` and no script.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .social_icons import MENU_ICON, NETWORK_NAMES, SOCIAL_ICONS


def _esc(s: str) -> str:
    # Same escaping as base_layout.escape_html (imported lazily there; duplicated to avoid a cycle).
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") \
        .replace('"', "&quot;").replace("'", "&#39;")


@dataclass(frozen=True)
class ChromeLink:
    label: str
    href: str
    new_tab: bool = False
    children: tuple = ()  # ChromeLink: a menu dropdown group (label only, href ""), ADR-0004 §4


@dataclass(frozen=True)
class Chrome:
    header: dict = field(default_factory=dict)     # effective, dense (site_chrome.HEADER_DEFAULTS keys)
    footer_layout: str = "simple"
    footer_text: str = ""
    footer_links: tuple = ()                        # ChromeLink, resolved
    footer_columns: tuple = ()                      # (heading, (ChromeLink, ...))
    footer_social: tuple = ()                       # (network, url)
    show_copyright: bool = True
    nav: tuple = ()                                 # ChromeLink: the resolved menu (site_nav), groups nested
    current_href: str = ""                          # this page's href, for aria-current


def _a(item: ChromeLink, current: str = "", cls: str = "") -> str:
    attrs = f' class="{cls}"' if cls else ""
    attrs += f' href="{_esc(item.href)}"'
    if item.new_tab:
        attrs += ' target="_blank" rel="noopener noreferrer"'
    if current and item.href == current:
        attrs += ' aria-current="page"'
    return f"<a{attrs}>{_esc(item.label)}</a>"


def _item(item: ChromeLink, current: str) -> str:
    if item.children:  # one dropdown level; <details name> keeps one group open, no JavaScript
        return (f'<li class="site-nav__group"><details name="site-nav"><summary>{_esc(item.label)}</summary>'
                f"<ul>{_items(item.children, current)}</ul></details></li>")
    return f"<li>{_a(item, current)}</li>"


def _items(items, current: str) -> str:
    return "".join(_item(i, current) for i in items)


def _mobile_menu(nav, current: str) -> str:
    """The no-JS menu (ADR-0004 §4): the same list again inside ``details.site-menu``. The chrome
    module shows it up to 768px (every width for ``minimal``) and hides ``nav.site-nav`` there, so
    exactly one copy is ever displayed and screen readers announce one menu."""
    return (f'<details class="site-menu"><summary class="site-menu__toggle">{MENU_ICON}<span>Menu</span>'
            f'</summary>\n      <nav class="site-menu__nav" aria-label="Main"><ul>{_items(nav, current)}</ul>'
            f'</nav></details>')


def _brand(site_name: str, logo_url: str, header: dict, base_path: str) -> str:
    logo = logo_url if header.get("show_logo", True) else ""
    show_title = header.get("show_title", True) or not logo  # never an empty home link
    img = f'<img class="site-logo" src="{_esc(logo)}" alt="{"" if show_title else _esc(site_name)}">' if logo else ""
    title = f'<span class="site-title">{_esc(site_name)}</span>' if show_title else ""
    return f'<a class="site-brand" href="{_esc(base_path.rstrip("/"))}/">{img}{title}</a>'


def render_header(chrome: Chrome, site_name: str, logo_url: str, base_path: str = "") -> str:
    """``<header class="site-header site-header--{layout}[ site-header--sticky]">…</header>``."""
    header, nav, current = chrome.header, chrome.nav, chrome.current_href
    layout = header.get("layout", "classic")
    if layout == "split" and len(nav) < 2:
        layout = "centered"
    classes = f"site-header site-header--{layout}" + (" site-header--sticky" if header.get("sticky") else "")
    brand = _brand(site_name, logo_url, header, base_path)
    menu = f"\n    {_mobile_menu(nav, current)}" if nav else ""
    if layout == "split":
        half = (len(nav) + 1) // 2
        body = (f'<nav class="site-nav site-nav--split" aria-label="Main">'
                f'<ul class="site-nav__start">{_items(nav[:half], current)}</ul>\n      {brand}\n      '
                f'<ul class="site-nav__end">{_items(nav[half:], current)}</ul></nav>{menu}')
    elif layout == "minimal":
        body = brand + menu
    else:
        body = brand + (f'\n    <nav class="site-nav" aria-label="Main"><ul>{_items(nav, current)}</ul></nav>{menu}'
                        if nav else "")
    return f'<header class="{classes}">\n    {body}\n  </header>'


def render_footer(chrome: Chrome, site_name: str, year: str = "") -> str:
    """``<footer class="site-footer site-footer--{layout}">…</footer>``: whichever of columns, social,
    links, text and copyright are set; the layout class decides the arrangement (chrome CSS module)."""
    parts = []
    if chrome.footer_columns:
        cols = "".join(
            '<div class="site-footer__col">'
            + (f'<h2 class="site-footer__heading">{_esc(heading)}</h2>' if heading else "")
            + (f"<ul>{_items(links, '')}</ul>" if links else "")
            + "</div>"
            for heading, links in chrome.footer_columns
        )
        parts.append(f'<div class="site-footer__columns">{cols}</div>')
    if chrome.footer_social:
        icons = "".join(
            f'<li><a class="site-footer__social-link" href="{_esc(url)}" aria-label="{_esc(NETWORK_NAMES[net])}">'
            f"{SOCIAL_ICONS[net]}</a></li>"
            for net, url in chrome.footer_social if net in SOCIAL_ICONS
        )
        parts.append(f'<ul class="site-footer__social">{icons}</ul>')
    if chrome.footer_links:
        parts.append(f'<ul class="site-footer__links">{_items(chrome.footer_links, "")}</ul>')
    if chrome.footer_text:
        parts.append(f'<p class="site-footer__text">{_esc(chrome.footer_text)}</p>')
    if chrome.show_copyright:
        yr = f"{_esc(year)} " if year else ""
        parts.append(f'<p class="site-footer__copy">&copy; {yr}{_esc(site_name)}</p>')
    if chrome.footer_layout == "social" and chrome.footer_social and chrome.footer_columns:
        parts.insert(0, parts.pop(1))  # social row first, above the columns
    inner = "".join(f"\n    {p}" for p in parts)
    return f'<footer class="site-footer site-footer--{chrome.footer_layout}">{inner}\n  </footer>'
