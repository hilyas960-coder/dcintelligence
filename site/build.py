#!/usr/bin/env python3
"""
GridScope static site generator.

Reads data/projects.json (the normalized output of your connector pipeline) and
renders a programmatic-SEO site into dist/.

Pipeline mapping (see context-engineering: project-development):
    acquire -> prepare -> process -> parse  (your connectors)  ->  RENDER (this file)

Playbooks used (see marketing-skills: programmatic-seo):
    Locations  -> /data-centers/<county>/      one page per county, with computed stats
    Profiles   -> /operators/<operator>/       one page per operator
    Detail     -> /projects/<id>/              one page per project

Run:  python3 build.py     then preview:  cd dist && python3 -m http.server 8000
No third-party dependencies.
"""
import json
import os
import re
import shutil
import html
from collections import defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data", "projects.json")
ASSETS = os.path.join(ROOT, "assets")
DIST = os.path.join(ROOT, "dist")


# ---------- helpers ----------
def slugify(s):
    s = s.lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


def esc(s):
    return html.escape(str(s), quote=True)


def num(n):
    return "{:,}".format(n) if isinstance(n, (int, float)) else "—"


def badge(status):
    return '<span class="badge b-{}">{}</span>'.format(slugify(status), esc(status))


def write(path, content):
    full = os.path.join(DIST, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)


# ---------- load ----------
with open(DATA, encoding="utf-8") as f:
    payload = json.load(f)

META = payload["meta"]
PROJECTS = payload["projects"]
SITE = META["site_name"]
# Canonical origin for absolute URLs (sitemap, canonical, OG). Env overrides the
# data file so CI can point it at the deploy host without editing data.
BASE = os.environ.get("BASE_URL", META.get("base_url", "")).rstrip("/")

# Base path for hosting under a subdirectory (e.g. GitHub project Pages serve at
# /<repo>/). Set via the BASE_PATH env var at build time; empty = served at root.
BASE_PATH = os.environ.get("BASE_PATH", "").rstrip("/")


def link(path):
    """Prefix an internal absolute path with BASE_PATH. Idempotent and safe to
    call on already-prefixed paths, so links can be wrapped anywhere."""
    if not path.startswith("/"):
        return path
    if BASE_PATH and (path == BASE_PATH or path.startswith(BASE_PATH + "/")):
        return path
    return BASE_PATH + path


# derive slugs + canonical urls onto each project (prefixed for the live host)
for p in PROJECTS:
    p["state_slug"] = slugify(p["state"])
    p["county_slug"] = slugify(p["county"])
    p["operator_slug"] = slugify(p["operator"])
    p["url"] = link("/projects/{}/".format(p["id"]))
    p["county_url"] = link("/data-centers/{}/".format(p["county_slug"]))
    p["operator_url"] = link("/operators/{}/".format(p["operator_slug"]))
    p["state_url"] = link("/data-centers/state/{}/".format(p["state_slug"]))

# ---------- aggregates ----------
by_county = defaultdict(list)
by_operator = defaultdict(list)
by_state = defaultdict(list)
for p in PROJECTS:
    by_county[p["county_slug"]].append(p)
    by_operator[p["operator_slug"]].append(p)
    by_state[p["state_slug"]].append(p)


def agg(rows):
    total_mw = sum(r.get("capacity_mw") or 0 for r in rows)
    statuses = defaultdict(int)
    for r in rows:
        statuses[r["status"]] += 1
    ops = sorted({r["operator"] for r in rows})
    return {
        "count": len(rows),
        "total_mw": total_mw,
        "statuses": dict(statuses),
        "operators": ops,
    }


TOTAL = agg(PROJECTS)


# ---------- shared layout ----------
def layout(title, description, canonical, body, breadcrumbs=None, schema_blocks=None, extra_head=""):
    crumbs_html = ""
    crumb_schema = ""
    if breadcrumbs:
        parts = []
        items = []
        for i, (label, href) in enumerate(breadcrumbs):
            if href:
                parts.append('<a href="{}">{}</a>'.format(link(href), esc(label)))
            else:
                parts.append(esc(label))
            items.append({
                "@type": "ListItem", "position": i + 1, "name": label,
                "item": BASE + link(href) if href else BASE + link(canonical),
            })
        crumbs_html = '<div class="wrap"><div class="crumbs">{}</div></div>'.format(" / ".join(parts))
        crumb_schema = json.dumps({
            "@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": items
        })

    schema_html = ""
    blocks = ([crumb_schema] if crumb_schema else []) + (schema_blocks or [])
    for b in blocks:
        schema_html += '<script type="application/ld+json">{}</script>\n'.format(b)

    banner = ""
    if META.get("is_sample_data"):
        banner = ('<div class="sample-banner"><strong>Sample data</strong> — '
                  'this site is rendered from placeholder records. Replace '
                  '<code>data/projects.json</code> with your pipeline output.</div>')

    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{base}{canon}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:type" content="website">
<meta property="og:url" content="{base}{canon}">
<link rel="stylesheet" href="{bp}/assets/styles.css">
{schema}{extra_head}
</head>
<body>
{banner}
<header class="site"><div class="wrap">
  <a class="logo" href="{bp}/">Grid<span>Scope</span></a>
  <nav class="main">
    <a href="{bp}/data-centers/">Counties</a>
    <a href="{bp}/operators/">Operators</a>
    <a href="{bp}/#alerts">Get alerts</a>
  </nav>
</div></header>
{crumbs}
<main>
{body}
</main>
<footer class="site"><div class="wrap">
  <p>{site} — {tagline}.</p>
  <p>Data aggregated from public sources (county permits, rezoning filings, utility queues, EIA).
     Last updated {updated}. <a href="{bp}/#alerts">Get new-project alerts →</a></p>
</div></footer>
</body>
</html>""".format(
        title=esc(title), desc=esc(description), base=BASE, canon=link(canonical), bp=BASE_PATH,
        schema=schema_html, extra_head=extra_head, banner=banner, crumbs=crumbs_html,
        body=body, site=esc(SITE), tagline=esc(META["tagline"]), updated=esc(META["last_updated"]),
    )


def stat_cards(cards):
    out = '<div class="stats">'
    for n, l in cards:
        out += '<div class="stat"><div class="n">{}</div><div class="l">{}</div></div>'.format(n, esc(l))
    return out + "</div>"


def project_table(rows, with_county=True):
    head = "<th>Project</th><th>Operator</th><th>Status</th><th class='num'>Capacity</th>"
    body = ""
    for p in sorted(rows, key=lambda r: -(r.get("capacity_mw") or 0)):
        loc = '<div style="color:var(--muted);font-size:12px">{}, {}</div>'.format(
            esc(p["county"]), esc(p["state"])) if with_county else ""
        body += (
            "<tr><td><a href='{url}'>{name}</a>{loc}</td>"
            "<td><a href='{ourl}'>{op}</a></td>"
            "<td>{badge}</td>"
            "<td class='num'>{mw} MW</td></tr>"
        ).format(url=p["url"], name=esc(p["name"]), loc=loc, ourl=p["operator_url"],
                 op=esc(p["operator"]), badge=badge(p["status"]), mw=num(p.get("capacity_mw")))
    return "<table><thead><tr>{}</tr></thead><tbody>{}</tbody></table>".format(head, body)


def capture_block():
    return """
<div class="capture" id="alerts">
  <h2>Get notified the moment a new project is filed</h2>
  <p class="sub">Free email alerts when a new data center permit, rezoning, or interconnection
     request appears in the counties you care about.</p>
  <form action="https://formspree.io/f/your-id" method="POST">
    <input type="email" name="email" placeholder="you@company.com" required>
    <button type="submit">Get alerts</button>
  </form>
  <p class="fine">Free. Unsubscribe anytime. Paid plans unlock capacity (MW), parcel detail,
     full pipeline history, and API access.</p>
</div>"""


# ---------- pages ----------
def build_home():
    rows_json = json.dumps([
        {"name": p["name"], "operator": p["operator"], "county": p["county"], "state": p["state"],
         "status": p["status"], "capacity_mw": p.get("capacity_mw"), "url": p["url"],
         "operator_url": p["operator_url"], "lat": p.get("lat"), "lng": p.get("lng")}
        for p in PROJECTS
    ])
    states = sorted({p["state"] for p in PROJECTS})
    statuses = sorted({p["status"] for p in PROJECTS})

    county_cards = ""
    for slug, rows in sorted(by_county.items(), key=lambda kv: -len(kv[1])):
        a = agg(rows)
        county_cards += (
            "<div class='card'><h3><a href='{url}'>{name}</a></h3>"
            "<div class='meta'>{c} projects · {mw} MW tracked</div></div>"
        ).format(url=rows[0]["county_url"], name=esc(rows[0]["county"]), c=a["count"], mw=num(a["total_mw"]))

    op_cards = ""
    for slug, rows in sorted(by_operator.items(), key=lambda kv: -sum((r.get("capacity_mw") or 0) for r in kv[1])):
        a = agg(rows)
        op_cards += (
            "<div class='card'><h3><a href='{url}'>{name}</a></h3>"
            "<div class='meta'>{c} projects · {mw} MW</div></div>"
        ).format(url=rows[0]["operator_url"], name=esc(rows[0]["operator"]), c=a["count"], mw=num(a["total_mw"]))

    counties_map = {}
    for slug, rows in by_county.items():
        a = agg(rows)
        counties_map[slug] = {"name": rows[0]["county"], "url": rows[0]["county_url"],
                              "count": a["count"], "mw": a["total_mw"]}
    counties_json = json.dumps(counties_map)

    state_opts = "".join("<option>{}</option>".format(esc(s)) for s in states)
    status_opts = "".join("<option>{}</option>".format(esc(s)) for s in statuses)

    body = """
<div class="hero"><div class="wrap">
  <h1>Track every U.S. data center & power project — before your competitors do.</h1>
  <p class="lede">{site} aggregates public permits, rezoning filings, utility interconnection
     queues and EIA data into one continuously updated, searchable database.</p>
  {stats}
</div></div>

<section><div class="wrap">
  <h2>Project map</h2>
  <p class="sub">Every tracked project, plotted. Marker size reflects capacity; click for details.</p>
  <div id="map"></div>
  <div class="map-legend">
    <span><span class="dot" style="background:#fbbf24"></span> Proposed</span>
    <span><span class="dot" style="background:#22d3ee"></span> Permitted</span>
    <span><span class="dot" style="background:#60a5fa"></span> Under construction</span>
    <span><span class="dot" style="background:#34d399"></span> Operational</span>
  </div>
</div></section>

<section><div class="wrap">
  <h2>Project tracker</h2>
  <p class="sub">Search {count} tracked projects. Filter by status and state.</p>
  <div class="toolbar">
    <input id="q" type="search" placeholder="Search by project, operator, or county…">
    <select id="status"><option value="">All statuses</option>{status_opts}</select>
    <select id="stateFilter"><option value="">All states</option>{state_opts}</select>
  </div>
  <p class="sub" id="resultCount"></p>
  <table><thead><tr><th>Project</th><th>Operator</th><th>Status</th><th class="num">Capacity</th></tr></thead>
  <tbody id="rows"></tbody></table>
</div></section>

<div class="wrap">{capture}</div>

<section><div class="wrap">
  <h2>Browse by county</h2>
  <p class="sub">Per-county pipelines with computed capacity and status breakdowns.</p>
  <div class="grid">{county_cards}</div>
</div></section>

<section><div class="wrap">
  <h2>Browse by operator</h2>
  <p class="sub">Every tracked project, grouped by the company behind it.</p>
  <div class="grid">{op_cards}</div>
</div></section>

<script>window.__BASE__ = "{bp}";</script>
<script>window.__PROJECTS__ = {rows_json};</script>
<script>window.__COUNTIES__ = {counties_json};</script>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"
  integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" crossorigin=""></script>
<script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
<script src="{bp}/assets/app.js"></script>
""".format(
        bp=BASE_PATH,
        site=esc(SITE), count=TOTAL["count"], capture=capture_block(), counties_json=counties_json,
        stats=stat_cards([
            (num(TOTAL["count"]), "projects tracked"),
            (num(TOTAL["total_mw"]) + " MW", "capacity in pipeline"),
            (len(by_county), "counties covered"),
            (len(by_operator), "operators"),
        ]),
        county_cards=county_cards, op_cards=op_cards,
        state_opts=state_opts, status_opts=status_opts, rows_json=rows_json,
    )

    schema = [
        json.dumps({
            "@context": "https://schema.org", "@type": "WebSite", "name": SITE, "url": BASE + "/",
            "description": META["tagline"],
            "potentialAction": {"@type": "SearchAction",
                                "target": BASE + "/?q={search_term_string}",
                                "query-input": "required name=search_term_string"},
        }),
        json.dumps({
            "@context": "https://schema.org", "@type": "Dataset",
            "name": SITE + " — U.S. data center & power infrastructure projects",
            "description": META["tagline"], "url": BASE + "/",
            "creator": {"@type": "Organization", "name": SITE},
        }),
    ]
    leaflet_css = (
        '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" '
        'integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=" crossorigin="" />'
        '<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css" />'
        '<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css" />')
    write("index.html", layout(
        "{} — U.S. Data Center & Power Project Tracker".format(SITE),
        META["tagline"], "/", body, schema_blocks=schema, extra_head=leaflet_css))


def build_county_index():
    cards = ""
    for slug, rows in sorted(by_county.items(), key=lambda kv: kv[1][0]["county"]):
        a = agg(rows)
        cards += (
            "<div class='card'><h3><a href='{url}'>{name}, {st}</a></h3>"
            "<div class='meta'>{c} projects · {mw} MW</div></div>"
        ).format(url=rows[0]["county_url"], name=esc(rows[0]["county"]),
                 st=esc(rows[0]["state"]), c=a["count"], mw=num(a["total_mw"]))
    body = """
<div class="hero"><div class="wrap">
  <h1>Data center projects by county</h1>
  <p class="lede">{n} counties tracked across the U.S. Select a county to see its full pipeline.</p>
</div></div>
<section><div class="wrap"><div class="grid">{cards}</div></div></section>
""".format(n=len(by_county), cards=cards)
    write("data-centers/index.html", layout(
        "Data Center Projects by County | " + SITE,
        "Browse U.S. data center and power infrastructure projects by county.",
        "/data-centers/", body,
        breadcrumbs=[("Home", "/"), ("Counties", None)]))


def build_county_pages():
    for slug, rows in by_county.items():
        a = agg(rows)
        county = rows[0]["county"]
        state = rows[0]["state"]
        status_line = ", ".join("{} {}".format(v, k.lower()) for k, v in
                                sorted(a["statuses"].items(), key=lambda kv: -kv[1]))
        intro = (
            "{site} is tracking <strong>{c} data center {proj}</strong> in {county}, {state}, "
            "representing <strong>{mw} MW</strong> of planned and operational capacity across "
            "<strong>{nops} {opword}</strong>. Current status breakdown: {status}."
        ).format(site=esc(SITE), c=a["count"], proj="project" if a["count"] == 1 else "projects",
                 county=esc(county), state=esc(state), mw=num(a["total_mw"]),
                 nops=len(a["operators"]), opword="operator" if len(a["operators"]) == 1 else "operators",
                 status=esc(status_line))
        body = """
<div class="hero"><div class="wrap">
  <h1>Data center projects in {county}, {state}</h1>
  <p class="lede">{intro}</p>
  {stats}
</div></div>
<section><div class="wrap">
  <h2>Tracked projects</h2>
  {table}
</div></section>
<div class="wrap">{capture}</div>
""".format(
            county=esc(county), state=esc(state), intro=intro,
            stats=stat_cards([
                (a["count"], "projects"),
                (num(a["total_mw"]) + " MW", "capacity"),
                (len(a["operators"]), "operators"),
                (a["statuses"].get("Under Construction", 0) + a["statuses"].get("Proposed", 0), "in pipeline"),
            ]),
            table=project_table(rows, with_county=False), capture=capture_block(),
        )
        item_list = json.dumps({
            "@context": "https://schema.org", "@type": "ItemList",
            "name": "Data center projects in {}, {}".format(county, state),
            "numberOfItems": a["count"],
            "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": p["name"], "url": BASE + p["url"]}
                for i, p in enumerate(rows)
            ],
        })
        write("data-centers/{}/index.html".format(slug), layout(
            "Data Center Projects in {}, {} ({} tracked) | {}".format(county, state, a["count"], SITE),
            "Track {} data center projects in {}, {} — {} MW of capacity across permits, "
            "rezonings and interconnection filings.".format(a["count"], county, state, num(a["total_mw"])),
            "/data-centers/{}/".format(slug), body,
            breadcrumbs=[("Home", "/"), ("Counties", "/data-centers/"), (county, None)],
            schema_blocks=[item_list]))


def build_operator_index():
    cards = ""
    for slug, rows in sorted(by_operator.items(), key=lambda kv: kv[1][0]["operator"]):
        a = agg(rows)
        cards += (
            "<div class='card'><h3><a href='{url}'>{name}</a></h3>"
            "<div class='meta'>{c} projects · {mw} MW</div></div>"
        ).format(url=rows[0]["operator_url"], name=esc(rows[0]["operator"]), c=a["count"], mw=num(a["total_mw"]))
    body = """
<div class="hero"><div class="wrap">
  <h1>Data center operators</h1>
  <p class="lede">{n} operators tracked. Select one to see every project we're following.</p>
</div></div>
<section><div class="wrap"><div class="grid">{cards}</div></div></section>
""".format(n=len(by_operator), cards=cards)
    write("operators/index.html", layout(
        "Data Center Operators | " + SITE,
        "Browse data center operators and their U.S. project pipelines.",
        "/operators/", body,
        breadcrumbs=[("Home", "/"), ("Operators", None)]))


def build_operator_pages():
    for slug, rows in by_operator.items():
        a = agg(rows)
        op = rows[0]["operator"]
        counties = sorted({r["county"] + ", " + r["state"] for r in rows})
        intro = (
            "{site} is tracking <strong>{c} {proj}</strong> from {op}, totaling "
            "<strong>{mw} MW</strong> across <strong>{nc} {cword}</strong>: {clist}."
        ).format(site=esc(SITE), c=a["count"], proj="project" if a["count"] == 1 else "projects",
                 op=esc(op), mw=num(a["total_mw"]), nc=len(counties),
                 cword="county" if len(counties) == 1 else "counties",
                 clist=esc(", ".join(counties)))
        body = """
<div class="hero"><div class="wrap">
  <h1>{op} — data center projects</h1>
  <p class="lede">{intro}</p>
  {stats}
</div></div>
<section><div class="wrap">
  <h2>Tracked projects</h2>
  {table}
</div></section>
<div class="wrap">{capture}</div>
""".format(
            op=esc(op), intro=intro,
            stats=stat_cards([
                (a["count"], "projects"),
                (num(a["total_mw"]) + " MW", "capacity"),
                (len(counties), "counties"),
                (a["statuses"].get("Operational", 0), "operational"),
            ]),
            table=project_table(rows), capture=capture_block(),
        )
        org = json.dumps({
            "@context": "https://schema.org", "@type": "Organization", "name": op,
            "description": "Data center operator tracked by {} with {} project(s), {} MW.".format(
                SITE, a["count"], a["total_mw"]),
            "url": BASE + rows[0]["operator_url"],
        })
        write("operators/{}/index.html".format(slug), layout(
            "{} Data Center Projects ({} tracked) | {}".format(op, a["count"], SITE),
            "{} has {} tracked data center projects totaling {} MW across {} U.S. counties.".format(
                op, a["count"], num(a["total_mw"]), len(counties)),
            rows[0]["operator_url"], body,
            breadcrumbs=[("Home", "/"), ("Operators", "/operators/"), (op, None)],
            schema_blocks=[org]))


def build_project_pages():
    for p in PROJECTS:
        kv = """
<dl class="kv">
  <dt>Operator</dt><dd><a href="{ourl}">{op}</a></dd>
  <dt>Status</dt><dd>{badge}</dd>
  <dt>County</dt><dd><a href="{curl}">{county}, {state}</a></dd>
  <dt>Capacity</dt><dd>{mw} MW</dd>
  <dt>Building size</dt><dd>{sqft} sq ft</dd>
  <dt>Parcel</dt><dd>{parcel}</dd>
  <dt>Permit / filing</dt><dd>{permit}</dd>
  <dt>Filed</dt><dd>{date}</dd>
  <dt>Source</dt><dd><a href="{surl}" rel="nofollow">{source}</a></dd>
</dl>""".format(
            ourl=p["operator_url"], op=esc(p["operator"]), badge=badge(p["status"]),
            curl=p["county_url"], county=esc(p["county"]), state=esc(p["state"]),
            mw=num(p.get("capacity_mw")), sqft=num(p.get("building_sqft")),
            parcel=esc(p.get("parcel", "—")), permit=esc(p.get("permit_id", "—")),
            date=esc(p.get("permit_date", "—")), surl=esc(p.get("source_url", "#")),
            source=esc(p.get("source", "—")),
        )
        body = """
<div class="hero"><div class="wrap">
  <h1>{name}</h1>
  <p class="lede">{summary}</p>
</div></div>
<section><div class="wrap">
  <div class="detail-grid">
    <div class="panel">
      <h2>Project details</h2>
      {kv}
    </div>
    <div class="panel">
      <h2 class="lock">🔒 Unlock with alerts</h2>
      <p class="sub">Capacity history, parcel ownership, interconnection status and document
         links are available to subscribers. Get free alerts to start.</p>
      <p><a href="{bp}/#alerts">Get alerts →</a></p>
    </div>
  </div>
</div></section>
<div class="wrap">{capture}</div>
""".format(name=esc(p["name"]), summary=esc(p.get("summary", "")), kv=kv,
           capture=capture_block(), bp=BASE_PATH)

        place = json.dumps({
            "@context": "https://schema.org", "@type": "Place", "name": p["name"],
            "description": p.get("summary", ""),
            "address": {"@type": "PostalAddress", "addressLocality": p["county"],
                        "addressRegion": p["state"], "addressCountry": "US"},
            "geo": {"@type": "GeoCoordinates", "latitude": p.get("lat"), "longitude": p.get("lng")},
            "url": BASE + p["url"],
        })
        write("projects/{}/index.html".format(p["id"]), layout(
            "{} — {}, {} | {}".format(p["name"], p["county"], p["state"], SITE),
            "{} by {} in {}, {}. {} MW. Status: {}.".format(
                p["name"], p["operator"], p["county"], p["state"],
                num(p.get("capacity_mw")), p["status"]),
            p["url"], body,
            breadcrumbs=[("Home", "/"), ("Counties", "/data-centers/"),
                         (p["county"], p["county_url"]), (p["name"], None)],
            schema_blocks=[place]))


def build_sitemap_and_robots():
    urls = ["/", "/data-centers/", "/operators/"]
    urls += ["/data-centers/{}/".format(s) for s in by_county]
    urls += ["/operators/{}/".format(s) for s in by_operator]
    urls += [p["url"] for p in PROJECTS]
    items = "".join(
        "<url><loc>{}{}</loc><lastmod>{}</lastmod></url>".format(BASE, link(u), META["last_updated"])
        for u in urls)
    write("sitemap.xml",
          '<?xml version="1.0" encoding="UTF-8"?>\n'
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{}</urlset>'.format(items))
    write("robots.txt",
          "User-agent: *\nAllow: /\nSitemap: {}{}\n".format(BASE, link("/sitemap.xml")))


def ensure_counties_geojson():
    """Fetch real county boundary polygons for the counties in the dataset.

    Source: public Census/FIPS county GeoJSON. Cached to data/counties.geojson so
    it is fetched only once. Graceful: if offline, boundaries are skipped and the
    map still works. Replace the cache with your own county GIS layer anytime.
    """
    import urllib.request

    cache = os.path.join(ROOT, "data", "counties.geojson")
    if os.path.exists(cache):
        return cache

    # map base county name (no "County") + state FIPS -> our slug
    state_fips = {"virginia": "51"}
    wanted = {}  # (state_fips, base_name) -> slug
    for slug, rows in by_county.items():
        base = rows[0]["county"].replace(" County", "").strip()
        fips = state_fips.get(rows[0]["state_slug"])
        if fips:
            wanted[(fips, base)] = slug

    url = "https://raw.githubusercontent.com/plotly/datasets/master/geojson-counties-fips.json"
    try:
        with urllib.request.urlopen(url, timeout=45) as r:
            allgeo = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        print("  county boundaries: skipped (could not fetch source: {})".format(e))
        return None

    feats = []
    seen = set()
    for f in allgeo.get("features", []):
        props = f.get("properties", {})
        key = (props.get("STATE"), props.get("NAME"))
        # VA independent cities share a county's NAME — keep only LSAD "County",
        # and guard against any remaining duplicate slug.
        if key in wanted and props.get("LSAD", "County") == "County" and wanted[key] not in seen:
            props["slug"] = wanted[key]
            seen.add(wanted[key])
            feats.append(f)
    out = {"type": "FeatureCollection", "features": feats}
    with open(cache, "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    print("  county boundaries: cached {} of {} counties to data/counties.geojson".format(
        len(feats), len(by_county)))
    return cache


def main():
    if os.path.exists(DIST):
        shutil.rmtree(DIST)
    os.makedirs(DIST)
    shutil.copytree(ASSETS, os.path.join(DIST, "assets"))
    build_home()
    build_county_index()
    build_county_pages()
    build_operator_index()
    build_operator_pages()
    build_project_pages()
    build_sitemap_and_robots()

    geo = ensure_counties_geojson()
    if geo:
        os.makedirs(os.path.join(DIST, "data"), exist_ok=True)
        shutil.copy(geo, os.path.join(DIST, "data", "counties.geojson"))

    pages = sum(len(files) for _, _, files in os.walk(DIST) for f in [1])
    n_html = sum(1 for _, _, files in os.walk(DIST) for f in files if f.endswith(".html"))
    print("Built {} HTML pages into dist/".format(n_html))
    print("  - 1 homepage, {} county pages, {} operator pages, {} project pages".format(
        len(by_county), len(by_operator), len(PROJECTS)))
    print("Preview:  cd dist && python3 -m http.server 8000   ->  http://localhost:8000")


if __name__ == "__main__":
    main()
