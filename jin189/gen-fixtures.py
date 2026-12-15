"""Writes api/tests/fixtures/blocks/template_sample_{renderer}.{live,draft}.json (JIN-189 C1)."""
import json, sys
from pathlib import Path

OUT = Path(sys.argv[1])

def page(path):
    return {"kind": "page", "path": path}

def ext(url):
    return {"kind": "external", "url": url}

def ctx(pages, events=()):
    return {"tenant_slug": "sample", "site_id": "sample", "media_base": "/media/", "media": [],
            "pages": [{"path": p, "title": t} for p, t in pages], "posts": [], "events": list(events)}

def hero(i, heading, sub, cta=None, cta2=None, align="center"):
    p = {"id": i, "heading": heading, "subheading": sub, "align": align}
    if cta: p["cta"] = {"label": cta[0], "link": cta[1]}
    if cta2: p["cta2"] = {"label": cta2[0], "link": cta2[1]}
    return {"type": "Hero", "props": p}

def b(t, i, **props):
    return {"type": t, "props": {"id": i, **props}}

SAMPLES = {
    "business-generic": (
        ctx([("menu", "Menu"), ("about", "About"), ("visit", "Visit"), ("contact", "Contact")]),
        [
            hero("hero", "Fresh bread, baked before sunrise",
                 "Sourdough, pastries and good coffee on Harbour Street. Open from 7am, six days a week.",
                 ("See today’s bakes", page("menu")), ("Order a cake", page("contact"))),
            b("Features", "benefits", heading="Why the queue is worth it", columns=3, items=[
                {"icon": "leaf", "title": "Slow-proved dough",
                 "text": "Every loaf rests for 36 hours, so it tastes better and keeps for days."},
                {"icon": "coffee", "title": "Coffee roasted nearby",
                 "text": "Beans from a roaster two streets away, ground fresh for every cup."},
                {"icon": "truck", "title": "Free local delivery",
                 "text": "Orders over £20 reach you by 9am anywhere within three miles."},
            ]),
            b("Testimonials", "reviews", heading="What our regulars say", items=[
                {"quote": "The cinnamon buns sell out by ten, and now I know why.", "name": "Hannah",
                 "role": "Comes in every Saturday"},
                {"quote": "They made our wedding cake at a week’s notice. It was perfect.", "name": "Tom and Asha"},
                {"quote": "Best sourdough in town, and they remember my order.", "name": "Graham",
                 "role": "Neighbour"},
            ]),
            b("CallToAction", "cta", heading="Planning a party?",
              text="We bake celebration cakes and platters to order. Give us three days’ notice.",
              button={"label": "Ask about catering", "link": page("contact")}),
        ],
    ),
    "personal-tech": (
        ctx([("projects", "Projects"), ("writing", "Writing"), ("about", "About"), ("contact", "Contact")]),
        [
            hero("hero", "I build fast, accessible web apps",
                 "Front-end engineer in Leeds. TypeScript, React and careful testing.",
                 ("See my projects", page("projects")), ("Get in touch", page("contact")), align="left"),
            b("CardGrid", "projects", heading="Selected projects", columns=3, cards=[
                {"title": "Climbing wall bookings", "text": "React, TypeScript, Postgres. Cut check-in queues "
                 "from ten minutes to under one.", "link": page("projects"), "link_label": "Read the case study"},
                {"title": "Open data map of bus delays", "text": "SvelteKit, MapLibre. Used by the council to "
                 "plan three new bus lanes.", "link": page("projects"), "link_label": "Read the case study"},
                {"title": "Screen reader test kit", "text": "Node, Playwright. An open-source tool with 2,000 "
                 "weekly downloads.", "link": ext("https://github.com/"), "link_label": "View on GitHub"},
            ]),
            b("RichText", "bio", html="<h2>About me</h2><p>I have spent eight years building products for "
              "charities, councils and start-ups. I care about pages that load quickly on a cheap phone "
              "and work with a keyboard.</p>"),
            b("ButtonGroup", "links", buttons=[
                {"label": "GitHub", "link": ext("https://github.com/")},
                {"label": "Email me", "link": ext("mailto:hello@example.com"), "style": "outline"},
            ]),
        ],
    ),
    "personal-resume": (
        ctx([("experience", "Experience"), ("skills", "Skills"), ("contact", "Contact")]),
        [
            hero("hero", "Product designer in health tech",
                 "Ten years making NHS services simpler to use, from research to release.",
                 ("Download CV", ext("https://example.com/cv.pdf"))),
            b("CardGrid", "roles", heading="Experience", columns=2, cards=[
                {"title": "Lead product designer, Patchwork Health",
                 "text": "2021 to now. Redesigned shift booking for 40,000 clinicians."},
                {"title": "Senior designer, NHS Digital",
                 "text": "2018 to 2021. Led design for the repeat prescriptions service."},
                {"title": "Designer, Futuregov",
                 "text": "2015 to 2018. Worked with councils on social care and housing services."},
                {"title": "Junior designer, Studio North",
                 "text": "2013 to 2015. Websites and print for arts organisations in Manchester."},
            ]),
            b("RichText", "skills", html="<h2>Skills</h2><ul><li>User research and usability testing</li>"
              "<li>Interaction design and prototyping in Figma</li><li>Design systems and accessibility "
              "(WCAG 2.2)</li></ul>"),
            b("CallToAction", "cta", heading="Hiring a designer?",
              text="I am open to lead roles from March.", button={"label": "Get in touch", "link": page("contact")}),
        ],
    ),
    "musician-band": (
        ctx([("tour", "Tour"), ("music", "Music"), ("news", "News"), ("contact", "Contact")], events=[
            {"title": "Glasgow", "event_date": "2027-03-12", "venue": "St Luke’s"},
            {"title": "Manchester", "event_date": "2027-03-14", "venue": "Band on the Wall"},
            {"title": "Bristol", "event_date": "2027-03-18", "venue": "The Fleece"},
            {"title": "London", "event_date": "2027-03-20", "venue": "Union Chapel"},
        ]),
        [
            hero("hero", "Low Tide is out now",
                 "Ten new songs, recorded live in a Glasgow church. On tour across the UK this March.",
                 ("Get tickets", {"kind": "events"}), ("Listen", page("music"))),
            b("EventList", "tour", heading="Spring tour", display="cards", per_row=4, count=4),
            b("CardGrid", "records", heading="Records", columns=3, cards=[
                {"title": "Low Tide (2027)", "text": "Our third album. Ten songs about leaving the coast."},
                {"title": "Harbour Lights (2024)", "text": "The one with the brass section."},
                {"title": "Live at St Luke’s (2022)", "text": "Recorded in one take on a snowy night."},
            ]),
            b("CallToAction", "cta", heading="Never miss a show",
              text="One email when we announce dates. Nothing else.",
              button={"label": "Join the mailing list", "link": page("contact")}),
        ],
    ),
    "professional-services": (
        ctx([("services", "Services"), ("team", "Team"), ("fees", "Fees"), ("insights", "Insights"),
             ("contact", "Contact")]),
        [
            hero("hero", "Clear advice for growing companies",
                 "Chartered accountants for businesses of 5 to 200 people.",
                 ("Book a free call", page("contact")), ("See our fees", page("fees")), align="left"),
            b("Features", "services", heading="Tax, Audit and Advisory", columns=3, items=[
                {"icon": "dollar", "title": "Tax", "text": "Corporation tax, VAT and R&D claims, filed on time.",
                 "link": page("services"), "link_label": "Tax services"},
                {"icon": "shield", "title": "Audit", "text": "Statutory audits that keep to the timetable you agree.",
                 "link": page("services"), "link_label": "Audit services"},
                {"icon": "growth", "title": "Advisory", "text": "Forecasts, funding rounds and sale preparation.",
                 "link": page("services"), "link_label": "Advisory services"},
            ]),
            b("Stats", "numbers", items=[
                {"value": "35", "label": "Years in practice"},
                {"value": "400+", "label": "Client companies"},
                {"value": "12", "label": "Partners"},
                {"value": "1 day", "label": "Reply time"},
            ]),
            b("Testimonials", "quote", layout="single", items=[
                {"quote": "They found £40,000 in R&D relief we did not know we could claim.",
                 "name": "Sarah Okafor", "role": "Finance director, Brightwell Foods"},
            ]),
            b("CallToAction", "cta", heading="Talk to a partner this week",
              text="A free 30-minute call, with no obligation.", variant="secondary",
              button={"label": "Book a call", "link": page("contact")}),
        ],
    ),
}

for renderer, (context, content) in SAMPLES.items():
    stem = "template_sample_" + renderer
    for mode in ("live", "draft"):
        fx = {"mode": mode, "context": context,
              "doc": {"schema": 1, "root": {"props": {"title": stem}}, "content": content}}
        (OUT / f"{stem}.{mode}.json").write_text(json.dumps(fx, indent=1, ensure_ascii=False) + "\n")
print("ok")
