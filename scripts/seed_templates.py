#!/usr/bin/env python3
"""
Seed / migrate platform site templates (Task 1.33; T-32a versioning, ADR-0003 §5).

For each template below, in the TENANT#_platform partition only:
  - head TEMPLATE#{slug} missing  -> create it (metadata + components + base_renderer,
                                     latest_version=1, published_version=1)
  - head present                  -> SET only the attributes it lacks (base_renderer,
                                     latest_version, published_version); superadmin edits to
                                     name/description/tier are never overwritten
  - version TEMPLATE#{slug}#V#0001 missing -> write it (conditional put; never overwritten).
    Presets come from components.pages: one placeholder RichText block per section
    ("home" -> "_home"; compiler-generated paths like "blog" are skipped). V0001 allows exactly
    the 12 v1 blocks, the same as the V0001 that stage and prod already store.
  - version TEMPLATE#{slug}#V#0002 (T-47, ADR-0004 §1.5): the template's real design tokens
    (renderer DEFAULT_TOKENS, tokens_schema 2), same presets, the same 12 v1 blocks and the same
    legacy header/footer as V0001, so a site that updates to it changes only by the token CSS.
    Written only when the head's latest_version is 1 (no superadmin-authored versions yet);
    latest_version then becomes 2. published_version is never touched: publishing V0002, and
    updating sites to it, stay a superadmin decision in the admin UI. Sites pinned to V0001 are
    unaffected.
  - block releases (BLOCK_RELEASES: T-50, then T-51), after V0002, one version per release in
    order: when no version of the template allows any block of a release yet, append one new
    version (V{latest+1}) that copies the latest version's stored data unchanged (tokens,
    tokens_schema, presets, chrome) and adds the release's blocks as `true` to allowed_blocks. Nothing else is re-validated or reinterpreted (a legacy
    header/footer stays legacy, ADR-0004 §0), existing versions are never edited, and the new
    version is not published: a superadmin publishes it. A template whose latest allowed_blocks is
    empty or missing is skipped (its meaning is kept).
  - token releases (TOKEN_RELEASES: T-60b, then T-60f), after the block releases: for each template a
    release lists, when the release is not in any of its versions yet (a marker token is set, or for a
    release without markers every one of its token values is), append one new version that copies the
    latest version's stored data and layers the release's token values over its tokens. A latest
    version without tokens_schema 2 and without tokens (personal-tech on stage/prod: a superadmin V0002
    from before T-47) becomes tokens_schema 2 with the renderer's DEFAULT_TOKENS under the release's,
    as the seed's own V0002 would have been; one with schema-1 tokens is skipped (never reinterpreted,
    ADR-0004 §0). Not published; existing versions are never edited, so sites pinned to them are
    unaffected until their owner updates.
Idempotent: a second run performs no writes.

Usage:
  python scripts/seed_templates.py --table 9host-main
  python scripts/seed_templates.py --table 9host-main --dry-run
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))

from datetime import datetime, timezone  # noqa: E402

from blocks.catalog import BLOCKS, T50_BLOCKS, T51_BLOCKS, V1_BLOCKS  # noqa: E402
from template_schema import GENERATED_PATHS, presets_to_store, validate_version  # noqa: E402
from templates import TEMPLATE_RENDERERS  # noqa: E402
from templates.tokens_v2 import TOKENS_SCHEMA, is_schema2  # noqa: E402

# (release name, blocks it adds to every platform template's allowed_blocks), oldest first.
BLOCK_RELEASES = (("T-50", T50_BLOCKS), ("T-51", T51_BLOCKS))
# (release name, {slug: token values}, marker token keys or None), oldest first, after the block
# releases. Together they layer each renderer's CONTRAST_TOKENS over its DEFAULT_TOKENS (template
# defaults to WCAG AA, JIN-58); the values are frozen here as released, so a later release never
# changes an earlier one. Done for a template once any of its versions has a marker key (no version
# could before T-60b), or, without markers, all of the release's values.
TOKEN_RELEASES = (
    ("T-60b", {  # JIN-58 K5/K6
        "business-generic": {"muted": "#4b5563"},
        "personal-resume": {"muted": "#566375"},
        "personal-tech": {"on_primary": "#0e1117"},
        "professional-services": {"primary": "#0f766e", "secondary": "#115e59", "muted": "#566375"},
    }, ("muted", "on_primary")),
    ("T-60f", {  # JIN-125 R2/R3: musician-band links, buttons and footer; personal-resume hero alt button
        "musician-band": {"primary": "#f43f5e", "on_primary": "#0f0f0f", "muted": "#a3a3a3"},
        "personal-resume": {"primary": "#1d4ed8"},
    }, None),
)

TEMPLATES = [
    {
        "slug": "musician-band",
        "name": "Musician / Band",
        "description": "Band/artist site: bio, discography, tour dates, media",
        "tier_required": "FREE",
        "components": {
            "pages": ["home", "about", "music", "tour", "contact"],
            "sections": {
                "home": ["hero", "featured", "cta"],
                "about": ["bio", "band"],
                "music": ["discography", "player"],
                "tour": ["dates", "venues"],
                "contact": ["form", "links"],
            },
            "defaults": {"theme": "default", "layout": "single-column"},
        },
    },
    {
        "slug": "personal-tech",
        "name": "Personal Tech",
        "description": "Developer/tech portfolio: projects, blog, links",
        "tier_required": "FREE",
        "components": {
            "pages": ["home", "projects", "blog", "about", "contact"],
            "sections": {
                "home": ["hero", "projects-preview", "cta"],
                "projects": ["grid", "details"],
                "blog": ["posts", "sidebar"],
                "about": ["bio", "skills"],
                "contact": ["form", "links"],
            },
            "defaults": {"theme": "default", "layout": "single-column"},
        },
    },
    {
        "slug": "personal-resume",
        "name": "Personal Resume",
        "description": "Resume/CV: experience, skills, contact",
        "tier_required": "FREE",
        "components": {
            "pages": ["home", "experience", "skills", "contact"],
            "sections": {
                "home": ["hero", "summary"],
                "experience": ["timeline", "highlights"],
                "skills": ["categories", "tools"],
                "contact": ["form", "links"],
            },
            "defaults": {"theme": "default", "layout": "single-column"},
        },
    },
    {
        "slug": "professional-services",
        "name": "Professional Services",
        "description": "Consultant/agency: services, case studies, contact",
        "tier_required": "PRO",
        "components": {
            "pages": ["home", "services", "case-studies", "about", "contact"],
            "sections": {
                "home": ["hero", "services-preview", "cta"],
                "services": ["list", "details"],
                "case-studies": ["grid", "testimonials"],
                "about": ["bio", "team"],
                "contact": ["form", "consultation"],
            },
            "defaults": {"theme": "default", "layout": "single-column"},
        },
    },
    {
        "slug": "business-generic",
        "name": "Business Generic",
        "description": "Generic business: about, services, team, contact",
        "tier_required": "PRO",
        "components": {
            "pages": ["home", "about", "services", "team", "contact"],
            "sections": {
                "home": ["hero", "features", "cta"],
                "about": ["mission", "values"],
                "services": ["list", "pricing"],
                "team": ["grid", "bios"],
                "contact": ["form", "map"],
            },
            "defaults": {"theme": "default", "layout": "single-column"},
        },
    },
]

# Post-ADR-0004 templates: seeded directly at V0001 with schema-2 tokens, all 24 blocks, chrome v2
# header/footer, and structured starter page_presets. New heads start with published_version=0
# (unpublished draft) so a superadmin reviews and publishes them in /admin/templates.
V2_TEMPLATES = [
    {
        "slug": "writer-journal",
        "name": "Writer / Journal",
        "description": "Editorial journal for writers, essayists and newsletters: reading-first typography, archives and subscribe CTA",
        "tier_required": "FREE",
        "components": {
            "pages": ["home", "essays", "books", "about", "contact"],
            "sections": {
                "home": ["hero", "recent-essays", "subscribe"],
                "essays": ["intro", "archive"],
                "books": ["intro", "published-work", "reader-notes"],
                "about": ["bio", "faq"],
                "contact": ["correspondence", "links"],
            },
            "defaults": {"theme": "default", "layout": "single-column"},
        },
        "header": {"layout": "centered", "sticky": False, "show_logo": True, "show_title": True},
        "footer": {
            "layout": "simple",
            "text": "Dispatches on craft, books and quiet places.",
            "links": [],
            "show_copyright": True,
        },
        "page_presets": {
            "_home": {
                "schema": 1,
                "root": {"props": {"title": "Home"}},
                "content": [
                    {
                        "type": "Hero",
                        "props": {
                            "align": "left",
                            "heading": "Notes from the desk",
                            "subheading": "Essays on craft, slow reading and the work of paying attention.",
                            "cta": {"label": "Read the essays", "link": {"kind": "page", "path": "essays"}},
                        },
                    },
                    {
                        "type": "PostList",
                        "props": {
                            "heading": "Recent essays",
                            "count": 5,
                            "display": "list",
                            "show_date": True,
                            "show_excerpt": True,
                        },
                    },
                    {
                        "type": "CallToAction",
                        "props": {
                            "heading": "Read the Sunday letter",
                            "text": "One essay a week, no noise. Unsubscribe any time.",
                            "variant": "secondary",
                            "layout": "boxed",
                            "button": {"label": "Get in touch", "link": {"kind": "page", "path": "contact"}},
                        },
                    },
                ],
            },
            "essays": {
                "schema": 1,
                "root": {"props": {"title": "Essays"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": "<p>Long-form essays on books, craft, and ordinary attention, published each Sunday.</p>",
                        },
                    },
                    {
                        "type": "PostList",
                        "props": {
                            "heading": "Archive",
                            "count": 10,
                            "display": "list",
                            "show_date": True,
                            "show_excerpt": True,
                        },
                    },
                ],
            },
            "books": {
                "schema": 1,
                "root": {"props": {"title": "Books"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": "<p>Collected essays and monographs in print and digital editions.</p>",
                        },
                    },
                    {
                        "type": "CardGrid",
                        "props": {
                            "heading": "Published work",
                            "columns": 2,
                            "cards": [
                                {
                                    "title": "The Quiet Desk",
                                    "text": "Twelve essays on notebooks, daily practice and learning to look closely.",
                                },
                                {
                                    "title": "Letters from North Quay",
                                    "text": "A year of seasonal dispatches on architecture, walking and local memory.",
                                },
                            ],
                        },
                    },
                    {
                        "type": "Testimonials",
                        "props": {
                            "heading": "Reader notes",
                            "layout": "single",
                            "items": [
                                {
                                    "quote": "A rare corner of the internet that rewards slow reading and leaves you calmer than you arrived.",
                                    "name": "Clara Bennett",
                                    "role": "Editor, Folio Quarterly",
                                },
                            ],
                        },
                    },
                ],
            },
            "about": {
                "schema": 1,
                "root": {"props": {"title": "About"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": "<p>I am an essayist and independent publisher writing about craft, books and quiet places.</p>",
                        },
                    },
                    {
                        "type": "FAQ",
                        "props": {
                            "heading": "Questions",
                            "items": [
                                {
                                    "question": "How often do new essays appear?",
                                    "answer": "<p>One essay is published every Sunday morning, with occasional midweek reading notes.</p>",
                                },
                                {
                                    "question": "Are you available for talks or commissions?",
                                    "answer": "<p>Yes — please send a note via the contact page with dates and context.</p>",
                                },
                            ],
                        },
                    },
                ],
            },
            "contact": {
                "schema": 1,
                "root": {"props": {"title": "Contact"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": "<p>Reader letters, review copies and speaking enquiries are always welcome.</p>",
                        },
                    },
                    {
                        "type": "SocialLinks",
                        "props": {
                            "links": [
                                {"network": "email", "url": "mailto:hello@example.com"},
                                {"network": "bluesky", "url": "https://bsky.app/profile/example"},
                            ],
                            "style": "icons_labels",
                        },
                    },
                ],
            },
        },
    },
    {
        "slug": "boutique-studio",
        "name": "Boutique Studio & Agency",
        "description": "Refined architectural & agency studio template: case-study showcase, leadership team, practice manifesto and enquiry CTA",
        "tier_required": "BUSINESS",
        "components": {
            "pages": ["home", "projects", "practice", "team", "contact"],
            "sections": {
                "home": ["hero", "commissions", "stats", "capabilities", "testimonials", "cta"],
                "projects": ["intro", "archive"],
                "practice": ["philosophy", "process", "faq"],
                "team": ["ethos", "partners"],
                "contact": ["enquiries", "links"],
            },
            "defaults": {"theme": "default", "layout": "editorial"},
        },
        "header": {"layout": "classic", "sticky": True, "show_logo": True, "show_title": True},
        "footer": {
            "layout": "columns",
            "text": "Architecture, interiors and brand environments.",
            "show_copyright": True,
            "columns": [
                {
                    "heading": "Practice",
                    "links": [
                        {"label": "Projects", "link": {"kind": "page", "path": "projects", "url": "", "new_tab": False}},
                        {"label": "Approach", "link": {"kind": "page", "path": "practice", "url": "", "new_tab": False}},
                    ],
                },
                {
                    "heading": "Studio",
                    "links": [
                        {"label": "Team", "link": {"kind": "page", "path": "team", "url": "", "new_tab": False}},
                        {"label": "Contact", "link": {"kind": "page", "path": "contact", "url": "", "new_tab": False}},
                    ],
                },
            ],
        },
        "page_presets": {
            "_home": {
                "schema": 1,
                "root": {"props": {"title": "Home"}},
                "content": [
                    {
                        "type": "Hero",
                        "props": {
                            "align": "left",
                            "heading": "Architecture shaped by light, craft and permanence",
                            "subheading": "An independent design studio creating cultural spaces, residences and visual identities across North America.",
                            "cta": {"label": "View projects", "link": {"kind": "page", "path": "projects"}},
                            "cta2": {"label": "Start a brief", "link": {"kind": "page", "path": "contact"}},
                        },
                    },
                    {
                        "type": "CardGrid",
                        "props": {
                            "heading": "Selected commissions",
                            "columns": 3,
                            "cards": [
                                {
                                    "title": "Alder Pavilion",
                                    "text": "A cedar-and-limestone cultural gallery overlooking the harbour.",
                                    "link": {"kind": "page", "path": "projects"},
                                },
                                {
                                    "title": "Hollis House",
                                    "text": "Private courtyard residence anchored by cast concrete and warm oak.",
                                    "link": {"kind": "page", "path": "projects"},
                                },
                                {
                                    "title": "Atelier North",
                                    "text": "Flagship showroom and brand environment for a bespoke textile house.",
                                    "link": {"kind": "page", "path": "projects"},
                                },
                            ],
                        },
                    },
                    {
                        "type": "Stats",
                        "props": {
                            "heading": "The studio in brief",
                            "items": [
                                {"value": "16", "label": "Years in practice"},
                                {"value": "42", "label": "Built projects"},
                                {"value": "9", "label": "Design awards"},
                            ],
                            "section": {"bg": "tint", "width": "wide", "padding": "md"},
                        },
                    },
                    {
                        "type": "Features",
                        "props": {
                            "heading": "Capabilities",
                            "columns": 3,
                            "items": [
                                {
                                    "icon": "home",
                                    "title": "Spatial design",
                                    "text": "Architecture, interiors and site-specific material research from concept to handover.",
                                },
                                {
                                    "icon": "briefcase",
                                    "title": "Brand architecture",
                                    "text": "Cohesive visual identities, wayfinding and print systems built for physical spaces.",
                                },
                                {
                                    "icon": "lightbulb",
                                    "title": "Creative direction",
                                    "text": "Art direction, exhibition curation and strategic advisory for cultural leaders.",
                                },
                            ],
                        },
                    },
                    {
                        "type": "Testimonials",
                        "props": {
                            "heading": "Client perspectives",
                            "layout": "single",
                            "items": [
                                {
                                    "quote": "Their discipline with proportion and light turned a complex brief into a building people never want to leave.",
                                    "name": "Margaret Chen",
                                    "role": "Director, Civic Arts Foundation",
                                },
                            ],
                        },
                    },
                    {
                        "type": "CallToAction",
                        "props": {
                            "heading": "Begin a conversation",
                            "text": "We take on six new commissions each year. Share your brief and timeline with our partners.",
                            "layout": "split",
                            "tone": "brand",
                            "button": {"label": "Contact the studio", "link": {"kind": "page", "path": "contact"}},
                        },
                    },
                ],
            },
            "projects": {
                "schema": 1,
                "root": {"props": {"title": "Projects"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": "<p>Selected architectural, interior and brand commissions completed over the past decade.</p>",
                        },
                    },
                    {
                        "type": "CardGrid",
                        "props": {
                            "heading": "Archive",
                            "columns": 2,
                            "cards": [
                                {
                                    "title": "Alder Pavilion",
                                    "text": "Cultural gallery and sculpture garden designed around natural north light.",
                                },
                                {
                                    "title": "Hollis House",
                                    "text": "Quiet hillside residence pairing board-formed concrete with local timber.",
                                },
                                {
                                    "title": "Atelier North",
                                    "text": "Showroom architecture and tactile packaging system for a heritage mill.",
                                },
                                {
                                    "title": "Meridian Hotel",
                                    "text": "Thirty-room coastal hospitality refurbishment and custom furniture programme.",
                                },
                            ],
                        },
                    },
                ],
            },
            "practice": {
                "schema": 1,
                "root": {"props": {"title": "Practice"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": "<p>We believe enduring architecture begins with listening — to the site, its climate, and the people who will inhabit it for decades.</p>",
                        },
                    },
                    {
                        "type": "Features",
                        "props": {
                            "heading": "Our process",
                            "columns": 3,
                            "items": [
                                {
                                    "icon": "target",
                                    "title": "Brief & feasibility",
                                    "text": "Site analysis, programme definition and early massing studies.",
                                },
                                {
                                    "icon": "users",
                                    "title": "Collaborative design",
                                    "text": "Close iteration with engineers, fabricators and craftspeople.",
                                },
                                {
                                    "icon": "award",
                                    "title": "Detail & delivery",
                                    "text": "Full technical documentation and on-site stewardship through completion.",
                                },
                            ],
                        },
                    },
                    {
                        "type": "FAQ",
                        "props": {
                            "heading": "Working with us",
                            "items": [
                                {
                                    "question": "What project scales do you take on?",
                                    "answer": "<p>We work on private residences, cultural pavilions, hospitality interiors and flagship retail spaces.</p>",
                                },
                                {
                                    "question": "How far in advance should we reach out?",
                                    "answer": "<p>Most commissions begin three to six months before schematic design.</p>",
                                },
                                {
                                    "question": "Do you work outside your home city?",
                                    "answer": "<p>Yes — our partners lead projects across North America and Europe.</p>",
                                },
                            ],
                        },
                    },
                ],
            },
            "team": {
                "schema": 1,
                "root": {"props": {"title": "Team"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": "<p>Our studio is led by three hands-on partners supported by architects, interior designers and graphic directors.</p>",
                        },
                    },
                    {
                        "type": "Team",
                        "props": {
                            "heading": "Partners & leads",
                            "members": [
                                {
                                    "name": "Elena Vance",
                                    "role": "Founding Partner, Architecture",
                                    "bio": "Leads cultural and residential commissions with a focus on passive daylighting and timber structure.",
                                },
                                {
                                    "name": "Julian Mercer",
                                    "role": "Partner, Interiors & Objects",
                                    "bio": "Oversees hospitality environments, custom millwork and material provenance.",
                                },
                                {
                                    "name": "Nora Takahashi",
                                    "role": "Partner, Brand & Direction",
                                    "bio": "Directs identity systems, monographs and environmental graphics across all studio work.",
                                },
                            ],
                        },
                    },
                ],
            },
            "contact": {
                "schema": 1,
                "root": {"props": {"title": "Contact"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": "<p>New commission and press enquiries are reviewed weekly by our partners. Studios in Vancouver and New York.</p>",
                        },
                    },
                    {
                        "type": "SocialLinks",
                        "props": {
                            "links": [
                                {"network": "linkedin", "url": "https://linkedin.com/company/example"},
                                {"network": "instagram", "url": "https://instagram.com/example"},
                                {"network": "email", "url": "mailto:studio@example.com"},
                            ],
                            "style": "icons_labels",
                        },
                    },
                ],
            },
        },
    },
    {
        "slug": "cafe-restaurant",
        "name": "Café & Restaurant",
        "description": "Warm hospitality template for cafés, bakeries and restaurants: menu showcase, hours, catering and reservations",
        "tier_required": "PRO",
        "components": {
            "pages": ["home", "menu", "catering", "visit", "contact"],
            "sections": {
                "home": ["banner", "hero", "features", "testimonials", "cta"],
                "menu": ["menu-items", "dietary-notes"],
                "catering": ["overview", "packages", "cta"],
                "visit": ["hours", "map"],
                "contact": ["reservations", "social"],
            },
            "defaults": {"theme": "default", "layout": "single-column"},
        },
        "header": {"layout": "split", "sticky": True, "show_logo": True, "show_title": True},
        "footer": {
            "layout": "columns",
            "text": "Fresh seasonal cooking, baked in-house daily.",
            "show_copyright": True,
            "columns": [
                {
                    "heading": "Visit",
                    "links": [
                        {"label": "Hours & location", "link": {"kind": "page", "path": "visit", "url": "", "new_tab": False}},
                        {"label": "Contact", "link": {"kind": "page", "path": "contact", "url": "", "new_tab": False}},
                    ],
                },
                {
                    "heading": "Kitchen",
                    "links": [
                        {"label": "Menu", "link": {"kind": "page", "path": "menu", "url": "", "new_tab": False}},
                        {"label": "Private catering", "link": {"kind": "page", "path": "catering", "url": "", "new_tab": False}},
                    ],
                },
            ],
        },
        "page_presets": {
            "_home": {
                "schema": 1,
                "root": {"props": {"title": "Home"}},
                "content": [
                    {
                        "type": "Banner",
                        "props": {
                            "text": "Weekend brunch bookings are now open — reserve early for Saturday mornings.",
                            "tone": "accent",
                            "button": {"label": "Book a table", "link": {"kind": "page", "path": "visit"}},
                        },
                    },
                    {
                        "type": "Hero",
                        "props": {
                            "align": "center",
                            "heading": "Seasonal plates & morning bakes",
                            "subheading": "Wood-fired sourdough, small-lot coffee and neighbourhood dinners from Wednesday to Sunday.",
                            "cta": {"label": "View menu", "link": {"kind": "page", "path": "menu"}},
                            "cta2": {"label": "Hours & visit", "link": {"kind": "page", "path": "visit"}},
                        },
                    },
                    {
                        "type": "Features",
                        "props": {
                            "heading": "From our kitchen",
                            "columns": 3,
                            "items": [
                                {
                                    "icon": "coffee",
                                    "title": "Specialty coffee",
                                    "text": "Single-origin espresso and pour-over roasted weekly by local partners.",
                                },
                                {
                                    "icon": "leaf",
                                    "title": "Local farm produce",
                                    "text": "Vegetables, herbs and cheeses sourced directly from regional growers.",
                                },
                                {
                                    "icon": "clock",
                                    "title": "Baked fresh daily",
                                    "text": "Naturally leavened loaves, croissants and tarts out of the oven at 7am.",
                                },
                            ],
                        },
                    },
                    {
                        "type": "Testimonials",
                        "props": {
                            "heading": "From our guests",
                            "layout": "grid",
                            "items": [
                                {
                                    "quote": "The cardamom buns are still warm at eight in the morning, and Friday dinner feels like eating in a friend's dining room.",
                                    "name": "Hannah Mercer",
                                    "role": "Neighbourhood regular",
                                },
                                {
                                    "quote": "Thoughtful seasonal cooking without any fuss — our favourite spot for weekend brunch.",
                                    "name": "David Patel",
                                    "role": "Local food writer",
                                },
                            ],
                        },
                    },
                    {
                        "type": "CallToAction",
                        "props": {
                            "heading": "Hosting a gathering?",
                            "text": "Our kitchen prepares grazing boards, pastry boxes and private dinners for 12 to 80 guests.",
                            "layout": "split",
                            "tone": "accent",
                            "button": {"label": "Explore catering", "link": {"kind": "page", "path": "catering"}},
                        },
                    },
                ],
            },
            "menu": {
                "schema": 1,
                "root": {"props": {"title": "Menu"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": (
                                "<h2>Morning pastries</h2>"
                                "<p>Country sourdough loaf, brown-butter cardamom bun, almond croissant, and seasonal fruit galette.</p>"
                                "<h2>All-day plates</h2>"
                                "<p>Soft-scrambled eggs on toasted brioche, roasted squash tartine with whipped ricotta, and braised white beans with sourdough.</p>"
                                "<h2>Drinks</h2>"
                                "<p>House espresso, filter coffee, cold-pressed apple juice, and a short list of natural wines by the glass.</p>"
                            ),
                        },
                    },
                    {
                        "type": "FAQ",
                        "props": {
                            "heading": "Dietary notes",
                            "items": [
                                {
                                    "question": "Do you offer vegan and dairy-free options?",
                                    "answer": "<p>Yes — oat milk is available at no extra charge, and we bake a daily vegan focaccia and seasonal grain bowl.</p>",
                                },
                                {
                                    "question": "How do you handle food allergens?",
                                    "answer": "<p>Please let our counter team know before ordering. Full allergen charts are available at the bar, though all pastries are baked in a kitchen that handles wheat and nuts.</p>",
                                },
                            ],
                        },
                    },
                ],
            },
            "catering": {
                "schema": 1,
                "root": {"props": {"title": "Catering"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": "<p>Bring our bakery and kitchen to your studio breakfast, team lunch, or evening celebration with 48 hours' notice.</p>",
                        },
                    },
                    {
                        "type": "PricingTable",
                        "props": {
                            "heading": "Catering packages",
                            "plans": [
                                {
                                    "name": "Morning Pastry Box",
                                    "price": "$48",
                                    "period": "serves 10",
                                    "features": [
                                        "Assorted croissants & buns",
                                        "Seasonal fruit galettes",
                                        "Optional batch-brew coffee flask",
                                    ],
                                    "button": {"label": "Enquire now", "link": {"kind": "page", "path": "contact"}},
                                },
                                {
                                    "name": "Working Lunch",
                                    "price": "$24",
                                    "period": "per guest",
                                    "highlighted": True,
                                    "features": [
                                        "Sourdough tartines & focaccia",
                                        "Two seasonal market salads",
                                        "Afternoon cookies & brownies",
                                    ],
                                    "button": {"label": "Enquire now", "link": {"kind": "page", "path": "contact"}},
                                },
                                {
                                    "name": "Evening Supper",
                                    "price": "$65",
                                    "period": "per guest",
                                    "features": [
                                        "Shared antipasti & sourdough",
                                        "Choice of two seasonal mains",
                                        "Dedicated table service",
                                    ],
                                    "button": {"label": "Enquire now", "link": {"kind": "page", "path": "contact"}},
                                },
                            ],
                        },
                    },
                    {
                        "type": "CallToAction",
                        "props": {
                            "heading": "Custom menus for larger events",
                            "text": "Tell us your date, guest count and dietary needs and our head chef will reply within one business day.",
                            "layout": "boxed",
                            "button": {"label": "Get in touch", "link": {"kind": "page", "path": "contact"}},
                        },
                    },
                ],
            },
            "visit": {
                "schema": 1,
                "root": {"props": {"title": "Visit"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": (
                                "<h2>Opening hours</h2>"
                                "<p>Wednesday – Friday: 7:30am – 3:00pm &amp; 5:30pm – 10:00pm<br>"
                                "Saturday – Sunday: 8:00am – 4:00pm &amp; 5:30pm – 10:30pm<br>"
                                "Monday &amp; Tuesday: Closed</p>"
                                "<h2>Neighbourhood directions</h2>"
                                "<p>42 Oak Street, two blocks east of Central Station. Bike racks out front and step-free entry through the courtyard.</p>"
                            ),
                        },
                    },
                    {
                        "type": "Embed",
                        "props": {
                            "provider": "google_maps",
                            "embed_id": "Main Street Bakery",
                            "title": "Map to our café",
                        },
                    },
                ],
            },
            "contact": {
                "schema": 1,
                "root": {"props": {"title": "Contact"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": (
                                "<h2>Reservations &amp; private hire</h2>"
                                "<p>Counter seats are walk-in only. For tables of six or more, catering orders, or private evening hire, email "
                                "<a href=\"mailto:hello@example.com\">hello@example.com</a> or call (555) 014-8920.</p>"
                            ),
                        },
                    },
                    {
                        "type": "SocialLinks",
                        "props": {
                            "links": [
                                {"network": "instagram", "url": "https://instagram.com/example"},
                                {"network": "email", "url": "mailto:hello@example.com"},
                            ],
                            "style": "icons_labels",
                        },
                    },
                ],
            },
        },
    },
    {
        "slug": "creative-portfolio",
        "name": "Creative Portfolio",
        "description": "Gallery-first dark studio portfolio for photographers, visual artists, illustrators and filmmakers",
        "tier_required": "PRO",
        "components": {
            "pages": ["home", "work", "exhibitions", "about", "contact"],
            "sections": {
                "home": ["hero", "card-grid", "stats", "cta"],
                "work": ["overview", "gallery"],
                "exhibitions": ["statement", "upcoming-shows"],
                "about": ["bio", "disciplines"],
                "contact": ["representation", "social"],
            },
            "defaults": {"theme": "dark", "layout": "single-column"},
        },
        "header": {"layout": "minimal", "sticky": False, "show_logo": True, "show_title": True},
        "footer": {
            "layout": "social",
            "text": "Selected works & commissions · Available worldwide.",
            "show_copyright": True,
            # Preview-only (JIN-499): a version's footer.social shows in the superadmin template
            # preview and never renders on a tenant site. The template editor carries it into new
            # versions, which is harmless.
            "social": [
                {"network": "instagram", "url": "https://instagram.com/example"},
                {"network": "youtube", "url": "https://youtube.com/@example"},
                {"network": "email", "url": "mailto:studio@example.com"},
            ],
        },
        "page_presets": {
            "_home": {
                "schema": 1,
                "root": {"props": {"title": "Home"}},
                "content": [
                    {
                        "type": "Hero",
                        "props": {
                            "align": "left",
                            "heading": "Selected works, 2022–2026",
                            "subheading": "Architectural photography, editorial direction and quiet visual studies.",
                            "cta": {"label": "View work", "link": {"kind": "page", "path": "work"}},
                            "cta2": {"label": "Get in touch", "link": {"kind": "page", "path": "contact"}},
                        },
                    },
                    {
                        "type": "CardGrid",
                        "props": {
                            "heading": "Featured series",
                            "columns": 3,
                            "cards": [
                                {
                                    "title": "Concrete & Tide",
                                    "text": "Monochrome studies of brutalist sea walls along the Atlantic coast.",
                                    "link": {"kind": "page", "path": "work"},
                                },
                                {
                                    "title": "Winter Light",
                                    "text": "Large-format colour plates shot across northern studios in January.",
                                    "link": {"kind": "page", "path": "work"},
                                },
                                {
                                    "title": "Studio Portraits",
                                    "text": "Quiet sittings with architects, ceramicists and independent filmmakers.",
                                    "link": {"kind": "page", "path": "work"},
                                },
                            ],
                        },
                    },
                    {
                        "type": "Stats",
                        "props": {
                            "heading": "Practice in numbers",
                            "items": [
                                {"value": "48", "label": "Commissions"},
                                {"value": "12", "label": "Exhibitions"},
                                {"value": "6", "label": "Monograph features"},
                            ],
                        },
                    },
                    {
                        "type": "CallToAction",
                        "props": {
                            "heading": "Commission a series",
                            "text": "Available for editorial assignments, monographs and architectural shoots.",
                            "layout": "split",
                            "button": {"label": "Enquire now", "link": {"kind": "page", "path": "contact"}},
                        },
                    },
                ],
            },
            "work": {
                "schema": 1,
                "root": {"props": {"title": "Work"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": (
                                "<h2>Selected series</h2>"
                                "<p>Each body of work is photographed on medium- and large-format film and sequenced for print, exhibition and editorial commissions.</p>"
                            ),
                        },
                    },
                    {
                        "type": "Gallery",
                        "props": {
                            "source": "all",
                            "columns": 3,
                            "layout": "grid",
                            "captions": True,
                            "aspect": "landscape",
                        },
                    },
                ],
            },
            "exhibitions": {
                "schema": 1,
                "root": {"props": {"title": "Exhibitions"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": (
                                "<h2>Exhibitions &amp; screenings</h2>"
                                "<p>Upcoming gallery presentations, artist talks and monograph launches across Europe, North America and Japan.</p>"
                            ),
                        },
                    },
                    {
                        "type": "EventList",
                        "props": {
                            "heading": "Upcoming shows",
                            "count": 6,
                            "display": "cards",
                            "per_row": 2,
                        },
                    },
                ],
            },
            "about": {
                "schema": 1,
                "root": {"props": {"title": "About"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": (
                                "<h2>Biography</h2>"
                                "<p>Working between Lisbon, Montreal and Tokyo, the studio produces architectural photography, visual essays and art direction for cultural institutions and independent publishers.</p>"
                                "<h3>Selected clients</h3>"
                                "<p>Aperture, Domus, Kinfolk, Barbican Centre, Phaeton Press and Studio O.</p>"
                            ),
                        },
                    },
                    {
                        "type": "Features",
                        "props": {
                            "heading": "Disciplines",
                            "columns": 3,
                            "items": [
                                {
                                    "icon": "camera",
                                    "title": "Architectural photography",
                                    "text": "Natural-light documentation of civic buildings, galleries and private residences.",
                                },
                                {
                                    "icon": "sparkles",
                                    "title": "Art direction",
                                    "text": "Visual identity, campaign sequencing and print production for cultural releases.",
                                },
                                {
                                    "icon": "award",
                                    "title": "Archival editions",
                                    "text": "Signed pigment prints and museum-grade framing produced in small numbered runs.",
                                },
                            ],
                        },
                    },
                ],
            },
            "contact": {
                "schema": 1,
                "root": {"props": {"title": "Contact"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": (
                                "<h2>Representation &amp; licensing</h2>"
                                "<p>For new commissions, print editions or archive licensing, write to "
                                "<a href=\"mailto:studio@example.com\">studio@example.com</a>. Studio visits by appointment.</p>"
                            ),
                        },
                    },
                    {
                        "type": "SocialLinks",
                        "props": {
                            "links": [
                                {"network": "instagram", "url": "https://instagram.com/example"},
                                {"network": "bluesky", "url": "https://bsky.app/profile/example"},
                                {"network": "email", "url": "mailto:studio@example.com"},
                            ],
                            "style": "icons_labels",
                        },
                    },
                ],
            },
        },
    },
    {
        "slug": "saas-product",
        "name": "SaaS & Product Launch",
        "description": "High-conversion product & SaaS site: feature grids, social proof, pricing tiers, FAQ and launch CTAs",
        "tier_required": "BUSINESS",
        "components": {
            "pages": ["home", "features", "pricing", "customers", "contact"],
            "sections": {
                "home": ["banner", "hero", "stats", "features", "pricing", "faq", "cta"],
                "features": ["hero", "features", "card-grid"],
                "pricing": ["pricing", "faq"],
                "customers": ["testimonials", "stats"],
                "contact": ["channels", "buttons"],
            },
            "defaults": {"theme": "light", "layout": "single-column"},
        },
        "header": {"layout": "classic", "sticky": True, "show_logo": True, "show_title": True},
        "footer": {
            "layout": "columns",
            "text": "Built for fast-moving product teams.",
            "show_copyright": True,
            "columns": [
                {
                    "heading": "Product",
                    "links": [
                        {"label": "Features", "link": {"kind": "page", "path": "features", "url": "", "new_tab": False}},
                        {"label": "Pricing", "link": {"kind": "page", "path": "pricing", "url": "", "new_tab": False}},
                    ],
                },
                {
                    "heading": "Customers",
                    "links": [
                        {"label": "Case studies", "link": {"kind": "page", "path": "customers", "url": "", "new_tab": False}},
                        {"label": "Blog", "link": {"kind": "blog", "path": "", "url": "", "new_tab": False}},
                    ],
                },
                {
                    "heading": "Company",
                    "links": [
                        {"label": "Contact", "link": {"kind": "page", "path": "contact", "url": "", "new_tab": False}},
                    ],
                },
            ],
        },
        "page_presets": {
            "_home": {
                "schema": 1,
                "root": {"props": {"title": "Home"}},
                "content": [
                    {
                        "type": "Banner",
                        "props": {
                            "text": "Version 3.0 is live — instant rollbacks and team audit trails included.",
                            "tone": "brand",
                            "button": {"label": "See what's new", "link": {"kind": "page", "path": "features"}},
                        },
                    },
                    {
                        "type": "Hero",
                        "props": {
                            "align": "center",
                            "heading": "The workflow engine your team actually enjoys",
                            "subheading": "Automate handoffs, track releases and keep every stakeholder aligned from a single workspace.",
                            "cta": {"label": "View pricing", "link": {"kind": "page", "path": "pricing"}},
                            "cta2": {"label": "Explore features", "link": {"kind": "page", "path": "features"}},
                        },
                    },
                    {
                        "type": "Stats",
                        "props": {
                            "heading": "Trusted at scale",
                            "section": {"bg": "tint", "width": "wide", "padding": "md"},
                            "items": [
                                {"value": "99.99%", "label": "Uptime SLA"},
                                {"value": "4.2x", "label": "Faster releases"},
                                {"value": "18,000+", "label": "Active teams"},
                            ],
                        },
                    },
                    {
                        "type": "Features",
                        "props": {
                            "heading": "Everything you need to ship",
                            "columns": 3,
                            "items": [
                                {"icon": "zap", "title": "Instant workflows", "text": "Trigger release checks and approvals automatically on every merge."},
                                {"icon": "shield", "title": "Audit-ready security", "text": "Role-based permissions, SSO and immutable activity logs out of the box."},
                                {"icon": "chart", "title": "Delivery analytics", "text": "Spot bottlenecks early with cycle-time and deployment frequency metrics."},
                                {"icon": "cloud", "title": "Zero-downtime deploys", "text": "Progressive rollouts with one-click rollbacks across every region."},
                                {"icon": "code", "title": "Developer-first API", "text": "Typed SDKs, webhooks and CLI tooling that fit your existing stack."},
                                {"icon": "rocket", "title": "Ready in minutes", "text": "Connect your repository and invite your team without lengthy onboarding."},
                            ],
                        },
                    },
                    {
                        "type": "PricingTable",
                        "props": {
                            "heading": "Simple, predictable pricing",
                            "plans": [
                                {
                                    "name": "Starter",
                                    "price": "$19",
                                    "period": "/mo",
                                    "features": ["Up to 5 team members", "Unlimited workflows", "Community support"],
                                    "button": {"label": "Start free trial", "link": {"kind": "page", "path": "contact"}},
                                },
                                {
                                    "name": "Team",
                                    "price": "$49",
                                    "period": "/mo",
                                    "highlighted": True,
                                    "features": ["Up to 25 team members", "Release approvals & audit trails", "Priority support"],
                                    "button": {"label": "Get started", "link": {"kind": "page", "path": "contact"}},
                                },
                                {
                                    "name": "Enterprise",
                                    "price": "Custom",
                                    "features": ["Unlimited seats", "SAML SSO & custom SLA", "Dedicated solutions engineer"],
                                    "button": {"label": "Talk to sales", "link": {"kind": "page", "path": "contact"}},
                                },
                            ],
                        },
                    },
                    {
                        "type": "FAQ",
                        "props": {
                            "heading": "Frequently asked questions",
                            "items": [
                                {
                                    "question": "Is there a free trial?",
                                    "answer": "<p>Yes. Every workspace includes a full 14-day trial with no credit card required.</p>",
                                },
                                {
                                    "question": "Can we change plans as our team grows?",
                                    "answer": "<p>Upgrade, downgrade or switch between monthly and annual billing at any time from your workspace settings.</p>",
                                },
                                {
                                    "question": "Do you support SSO and audit logs?",
                                    "answer": "<p>Team and Enterprise plans include immutable audit logs, with SAML SSO available on Enterprise.</p>",
                                },
                            ],
                        },
                    },
                    {
                        "type": "CallToAction",
                        "props": {
                            "heading": "Ready to see it in action?",
                            "text": "Start a 14-day trial in minutes — no credit card required.",
                            "layout": "centered",
                            "tone": "brand",
                            "button": {"label": "Book a demo", "link": {"kind": "page", "path": "contact"}},
                        },
                    },
                ],
            },
            "features": {
                "schema": 1,
                "root": {"props": {"title": "Features"}},
                "content": [
                    {
                        "type": "Hero",
                        "props": {
                            "align": "left",
                            "heading": "Built for high-velocity product teams",
                            "subheading": "From pull request to production, keep every release predictable and observable.",
                            "cta": {"label": "View pricing", "link": {"kind": "page", "path": "pricing"}},
                        },
                    },
                    {
                        "type": "Features",
                        "props": {
                            "heading": "Core capabilities",
                            "columns": 4,
                            "items": [
                                {"icon": "zap", "title": "Automated gates", "text": "Enforce tests and sign-offs before any build reaches production."},
                                {"icon": "shield", "title": "SOC 2 controls", "text": "Exportable compliance evidence and fine-grained access policies."},
                                {"icon": "chart", "title": "Live telemetry", "text": "Track error budgets and latency regressions alongside each release."},
                                {"icon": "code", "title": "Open webhooks", "text": "Stream release events to Slack, Jira or your own internal tools."},
                            ],
                        },
                    },
                    {
                        "type": "CardGrid",
                        "props": {
                            "heading": "Built for every role",
                            "columns": 3,
                            "cards": [
                                {
                                    "title": "Engineering",
                                    "text": "Ship smaller changes more often with automated feature flags and instant rollbacks.",
                                    "link": {"kind": "page", "path": "customers"},
                                },
                                {
                                    "title": "Product",
                                    "text": "Coordinate staged rollouts and share live release notes without chasing status updates.",
                                    "link": {"kind": "page", "path": "customers"},
                                },
                                {
                                    "title": "Security & Ops",
                                    "text": "Review every production change with verifiable approvals and zero manual spreadsheets.",
                                    "link": {"kind": "page", "path": "contact"},
                                },
                            ],
                        },
                    },
                ],
            },
            "pricing": {
                "schema": 1,
                "root": {"props": {"title": "Pricing"}},
                "content": [
                    {
                        "type": "PricingTable",
                        "props": {
                            "heading": "Plans for every stage",
                            "plans": [
                                {
                                    "name": "Starter",
                                    "price": "$19",
                                    "period": "/mo",
                                    "features": ["Up to 5 team members", "Unlimited workflows", "Community support"],
                                    "button": {"label": "Start free trial", "link": {"kind": "page", "path": "contact"}},
                                },
                                {
                                    "name": "Team",
                                    "price": "$49",
                                    "period": "/mo",
                                    "highlighted": True,
                                    "features": ["Up to 25 team members", "Release approvals & audit trails", "Priority support"],
                                    "button": {"label": "Get started", "link": {"kind": "page", "path": "contact"}},
                                },
                                {
                                    "name": "Enterprise",
                                    "price": "Custom",
                                    "features": ["Unlimited seats", "SAML SSO & custom SLA", "Dedicated solutions engineer"],
                                    "button": {"label": "Talk to sales", "link": {"kind": "page", "path": "contact"}},
                                },
                            ],
                        },
                    },
                    {
                        "type": "FAQ",
                        "props": {
                            "heading": "Billing & security FAQ",
                            "items": [
                                {
                                    "question": "What happens when our 14-day trial ends?",
                                    "answer": "<p>You can choose a paid plan or pause your workspace without losing your configuration.</p>",
                                },
                                {
                                    "question": "Do you offer annual billing discounts?",
                                    "answer": "<p>Yes, annual plans include two months free compared with monthly billing.</p>",
                                },
                                {
                                    "question": "Where is workspace data hosted?",
                                    "answer": "<p>Choose US or EU data residency with encryption at rest and in transit.</p>",
                                },
                                {
                                    "question": "Can we get a custom security review or DPA?",
                                    "answer": "<p>Enterprise customers receive our SOC 2 Type II report, DPA and dedicated security review.</p>",
                                },
                            ],
                        },
                    },
                ],
            },
            "customers": {
                "schema": 1,
                "root": {"props": {"title": "Customers"}},
                "content": [
                    {
                        "type": "Testimonials",
                        "props": {
                            "heading": "What product leads say",
                            "layout": "grid",
                            "items": [
                                {
                                    "quote": "We cut release coordination time in half within our first month and haven't missed a Friday deploy window since.",
                                    "name": "Maya Lin",
                                    "role": "VP of Engineering, Northwind Cloud",
                                },
                                {
                                    "quote": "Having release checklists, feature flags and audit logs in one place made our SOC 2 audit effortless.",
                                    "name": "Daniel Okafor",
                                    "role": "Head of Platform, LedgerFlow",
                                },
                                {
                                    "quote": "Our product and engineering teams finally work from the same source of truth on every launch.",
                                    "name": "Hannah Lindqvist",
                                    "role": "Director of Product, HarborPay",
                                },
                            ],
                        },
                    },
                    {
                        "type": "Stats",
                        "props": {
                            "heading": "Customer outcomes",
                            "items": [
                                {"value": "52%", "label": "Fewer rollback incidents"},
                                {"value": "3.8x", "label": "Weekly deployment cadence"},
                                {"value": "99.95%", "label": "Customer satisfaction"},
                            ],
                        },
                    },
                ],
            },
            "contact": {
                "schema": 1,
                "root": {"props": {"title": "Contact"}},
                "content": [
                    {
                        "type": "RichText",
                        "props": {
                            "html": (
                                "<h2>Talk to our team</h2>"
                                "<p>Whether you're evaluating plans for a growing startup or need an enterprise security review, "
                                "we're happy to walk through your workflow.</p>"
                                "<p><strong>Sales:</strong> <a href=\"mailto:sales@example.com\">sales@example.com</a><br>"
                                "<strong>Support:</strong> <a href=\"mailto:support@example.com\">support@example.com</a></p>"
                            ),
                        },
                    },
                    {
                        "type": "ButtonGroup",
                        "props": {
                            "align": "left",
                            "buttons": [
                                {"label": "Book a demo", "link": {"kind": "external", "url": "https://example.com/demo"}, "style": "primary"},
                                {"label": "Email support", "link": {"kind": "external", "url": "mailto:support@example.com"}, "style": "outline"},
                            ],
                        },
                    },
                ],
            },
        },
    },
]


def v1_presets(components: dict) -> dict:
    """components.pages/sections -> {path: block doc}, one placeholder RichText per section."""
    presets = {}
    for page in components.get("pages") or []:
        path = "_home" if page == "home" else page
        if path in GENERATED_PATHS:
            continue
        title = page.replace("-", " ").title()
        sections = (components.get("sections") or {}).get(page) or ["content"]
        presets[path] = {
            "schema": 1,
            "root": {"props": {"title": title}},
            "content": [
                {"type": "RichText", "props": {
                    "html": f"<h2>{s.replace('-', ' ').title()}</h2><p>Placeholder text for this section.</p>"}}
                for s in sections
            ],
        }
    return presets


V0001_HEADER = {"show_logo": True, "nav_style": "default"}  # what validate_version stored before T-43
V0001_FOOTER = {"text": "", "links": []}


def v1_version(t: dict, now: str) -> dict:
    version = validate_version({"page_presets": v1_presets(t["components"]), "allowed_blocks": list(V1_BLOCKS)})
    version["page_presets"] = presets_to_store(version["page_presets"])
    # V0001 is the migration of the pre-versioning template, so it keeps the pre-T-43 header/footer
    # shape everywhere: a fresh environment seeds the same legacy-chrome V0001 that stage and prod
    # already store (ADR-0004 §3.2: only versions written from T-43 on switch to chrome v2).
    version["header"] = dict(V0001_HEADER)
    version["footer"] = {**V0001_FOOTER, "links": []}
    # ...and no tokens_schema: V0001 stores exactly what it stored before T-47 (ADR-0004 §0, §1.5).
    version.pop("tokens_schema", None)
    version["created_at"] = now
    return version


def v2_version(t: dict, now: str) -> dict:
    """V0002: the renderer's DEFAULT_TOKENS as a tokens_schema 2 version (ADR-0004 §1.5). Chrome
    stays V0001's legacy header/footer, so updating a site to V0002 changes only its token CSS."""
    renderer = TEMPLATE_RENDERERS[t["slug"]]
    version = validate_version({"tokens": dict(renderer.DEFAULT_TOKENS), "page_presets": v1_presets(t["components"]),
                                "allowed_blocks": list(V1_BLOCKS)})
    version["page_presets"] = presets_to_store(version["page_presets"])
    version["header"] = dict(V0001_HEADER)
    version["footer"] = {**V0001_FOOTER, "links": []}
    version["created_at"] = now
    return version


def seed(store, dry_run: bool = False, now: str | None = None) -> dict:
    """Migrate/seed every template through TenantStore. Returns write counts (planned on dry run)."""
    now = now or datetime.now(timezone.utc).isoformat()
    counts = {"heads_created": 0, "heads_updated": 0, "versions_created": 0, "token_versions_created": 0,
              "release_versions_created": 0, "token_release_versions_created": 0}
    tag = "[dry-run] " if dry_run else ""
    for t in TEMPLATES:
        slug = t["slug"]
        head = store.get_template(slug)
        if head is None:
            print(f"  {tag}create head {slug} ({t['name']})")
            counts["heads_created"] += 1
            if not dry_run:
                store.put_template_head(slug, {
                    "name": t["name"], "description": t["description"], "tier_required": t["tier_required"],
                    "components": t["components"], "base_renderer": slug, "latest_version": 1,
                    "published_version": 1, "deprecated": False, "created_at": now, "updated_at": now,
                }, create_only=True)
        else:
            missing = {}
            if not head.get("base_renderer"):
                missing["base_renderer"] = slug
            if not head.get("latest_version"):
                missing["latest_version"] = 1
            if head.get("published_version") is None:
                missing["published_version"] = 1
            if missing:
                print(f"  {tag}set {sorted(missing)} on head {slug}")
                counts["heads_updated"] += 1
                if not dry_run:
                    store.update_template_head(slug, missing)
        planned = []  # dry run: versions planned for this template but not written
        if store.get_template_version(slug, 1) is None:
            print(f"  {tag}write {slug} V0001")
            counts["versions_created"] += 1
            if not dry_run:
                store.put_template_version(slug, v1_version(t, now), n=1)
            else:
                planned.append({**v1_version(t, now), "version": 1})
        planned_v2 = counts["token_versions_created"]
        _seed_v2(store, t, head, now, dry_run, tag, counts)
        if dry_run and counts["token_versions_created"] > planned_v2:
            planned.append({**v2_version(t, now), "version": 2})
        for release, blocks in BLOCK_RELEASES:
            version = _add_release(store, slug, release, blocks, now, dry_run, tag, planned)
            if version is not None:
                counts["release_versions_created"] += 1
                if dry_run:
                    planned.append(version)
        for release, by_slug, markers in TOKEN_RELEASES:
            if slug not in by_slug:
                continue
            version = _add_token_release(store, slug, release, by_slug[slug], markers, now, dry_run, tag, planned)
            if version is not None:
                counts["token_release_versions_created"] += 1
                if dry_run:
                    planned.append(version)
    for t in V2_TEMPLATES:
        _seed_modern_template(store, t, now, dry_run, tag, counts)
    return counts


def _modern_v1_version(t: dict, now: str) -> dict:
    """Build and validate V0001 for a post-ADR-0004 template in V2_TEMPLATES."""
    renderer = TEMPLATE_RENDERERS[t["slug"]]
    version = validate_version({
        "tokens": {**renderer.DEFAULT_TOKENS, **renderer.CONTRAST_TOKENS},
        "allowed_blocks": list(BLOCKS),
        "page_presets": t["page_presets"],
        "header": t["header"],
        "footer": t["footer"],
    })
    version["page_presets"] = presets_to_store(version["page_presets"])
    version["created_at"] = now
    return version


def _seed_modern_template(store, t: dict, now: str, dry_run: bool, tag: str, counts: dict) -> None:
    slug = t["slug"]
    head = store.get_template(slug)
    if head is None:
        print(f"  {tag}create head {slug} ({t['name']})")
        counts["heads_created"] += 1
        if not dry_run:
            store.put_template_head(slug, {
                "name": t["name"],
                "description": t["description"],
                "tier_required": t["tier_required"],
                "components": t["components"],
                "base_renderer": slug,
                "latest_version": 1,
                "published_version": 0,
                "deprecated": False,
                "created_at": now,
                "updated_at": now,
            }, create_only=True)
    else:
        missing = {}
        if not head.get("base_renderer"):
            missing["base_renderer"] = slug
        if not head.get("latest_version"):
            missing["latest_version"] = 1
        if head.get("published_version") is None:
            missing["published_version"] = 0
        if missing:
            print(f"  {tag}set {sorted(missing)} on head {slug}")
            counts["heads_updated"] += 1
            if not dry_run:
                store.update_template_head(slug, missing)
    if store.get_template_version(slug, 1) is None:
        print(f"  {tag}write {slug} V0001 (v2 chrome, schema-2 tokens)")
        counts["versions_created"] += 1
        if not dry_run:
            store.put_template_version(slug, _modern_v1_version(t, now), n=1)


def _seed_v2(store, t: dict, head: dict | None, now: str, dry_run: bool, tag: str, counts: dict) -> None:
    slug = t["slug"]
    if store.get_template_version(slug, 2) is not None:
        return
    latest = int((head or {}).get("latest_version") or 1)
    if latest > 1:  # a superadmin already authored V0002+: never guess, report it
        print(f"  {tag}skip {slug} V0002 tokens: head is at V{latest:04d} without a V0002")
        return
    print(f"  {tag}write {slug} V0002 (design tokens, tokens_schema 2)")
    counts["token_versions_created"] += 1
    if not dry_run:
        store.put_template_version(slug, v2_version(t, now), n=2)
        store.update_template_head(slug, {"latest_version": 2})


def _add_release(store, slug: str, release: str, blocks, now: str, dry_run: bool, tag: str,
                 planned: list | None = None) -> dict | None:
    """Append V{latest+1} = the latest version's stored data + `blocks` allowed (see module doc).
    Returns the new version (with its number), or None when nothing is written. ``planned`` holds the
    versions this dry run planned but did not write (V0001, V0002, earlier releases), so a later
    release stacks on top of them."""
    versions = store.list_template_versions(slug) + list(planned or [])
    if any(b in (v.get("allowed_blocks") or {}) for v in versions for b in blocks):
        return None  # already released (or a superadmin added them): never re-added
    latest = max(versions, key=lambda v: v["version"], default=None)
    if not latest or not latest.get("allowed_blocks"):
        print(f"  {tag}skip {release} blocks for {slug}: latest allowed_blocks is empty")
        return None
    version = {k: v for k, v in latest.items() if k not in ("version", "slug", "created_at")}
    version["allowed_blocks"] = {**latest["allowed_blocks"], **{b: True for b in blocks}}
    version["created_at"] = now
    # Explicit n from the highest *stored* version, not head + 1: after a partial earlier run the
    # head can lag behind (e.g. V0002 written, head still at 1), and head + 1 would collide.
    n = latest["version"] + 1
    print(f"  {tag}write {slug} V{n:04d} (V{latest['version']:04d} + {release} blocks)")
    if not dry_run:
        store.put_template_version(slug, version, n=n)
        store.update_template_head(slug, {"latest_version": n})
    return {**version, "version": n}


def _add_token_release(store, slug: str, release: str, tokens: dict, markers, now: str, dry_run: bool,
                       tag: str, planned: list | None = None) -> dict | None:
    """Append V{latest+1} = the latest version's stored data with ``tokens`` layered over its tokens
    (see module doc). None when nothing is written: the release is already in a version, or the
    latest version has schema-1 tokens (they are never reinterpreted)."""
    versions = store.list_template_versions(slug) + list(planned or [])
    if any(_has_release(v.get("tokens") or {}, tokens, markers) for v in versions):
        return None  # already released (or a superadmin set them): never re-applied
    latest = max(versions, key=lambda v: v["version"], default=None)
    if not latest:
        return None
    base, note = latest.get("tokens") or {}, ""
    if not is_schema2(latest.get("tokens_schema")):
        if base:
            print(f"  {tag}skip {release} tokens for {slug}: V{latest['version']:04d} has tokens_schema 1 tokens")
            return None
        # No tokens to reinterpret: the template's own V0002 tokens, as the seed's V0002 would be.
        base, note = dict(TEMPLATE_RENDERERS[slug].DEFAULT_TOKENS), ", tokens_schema 2 from the template defaults"
    version = {k: v for k, v in latest.items() if k not in ("version", "slug", "created_at")}
    version["tokens"] = {**base, **tokens}
    if note:
        version["tokens_schema"] = TOKENS_SCHEMA
    version["created_at"] = now
    n = latest["version"] + 1  # from the highest stored version, as in _add_release
    print(f"  {tag}write {slug} V{n:04d} (V{latest['version']:04d} + {release} tokens{note})")
    if not dry_run:
        store.put_template_version(slug, version, n=n)
        store.update_template_head(slug, {"latest_version": n})
    return {**version, "version": n}


def _has_release(stored: dict, tokens: dict, markers) -> bool:
    if markers is not None:
        return any(k in stored for k in markers)
    return all(stored.get(k) == v for k, v in tokens.items())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Seed / migrate platform site templates")
    parser.add_argument("--table", default=os.environ.get("DYNAMODB_TABLE", "9host-main"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    import boto3

    from tenant_store import DynamoDBTenantStore

    print(f"Seeding {len(TEMPLATES) + len(V2_TEMPLATES)} templates in table {args.table}{' (dry run)' if args.dry_run else ''}...")
    counts = seed(DynamoDBTenantStore(boto3.resource("dynamodb").Table(args.table)), args.dry_run)
    print(f"Done. {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
