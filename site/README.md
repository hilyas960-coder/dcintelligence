# GridScope — Data Center & Power Project Tracker (programmatic SEO site)

A zero-dependency static site generator that turns your normalized project data
into a programmatic-SEO website: one page per **county**, per **operator**, and per
**project**, each with unique computed stats, schema markup, and a sitemap.

This is the **render** stage of your pipeline:

```
acquire -> prepare -> process -> parse   (your connectors)   ->   render (this repo)
        \_________________________________________/                  build.py
                       data/projects.json
```

## Quick start

```bash
python3 build.py                       # generates dist/
cd dist && python3 -m http.server 8000 # preview at http://localhost:8000
```

No pip installs. Requires Python 3.8+.

## How it works

- **`data/projects.json`** — the only thing you edit. It's the contract your
  connector pipeline fills. Each project is one record. Replace the sample data
  with your real normalized output and re-run `build.py`.
- **`build.py`** — reads the JSON, computes per-county / per-operator aggregates,
  and renders static HTML. ~24 pages from 10 records; scales linearly.
- **`assets/`** — `styles.css` and `search.js` (client-side table filter), copied
  into `dist/` on build.

## The programmatic-SEO design (why it ranks, not just exists)

- **Playbooks:** Locations (`/data-centers/<county>/`) + Profiles
  (`/operators/<operator>/`), layered with project detail pages.
- **Unique value per page:** every county/operator page shows *computed* stats
  (project count, total MW, status breakdown, operator list) — not swapped
  variables. This is what avoids Google's thin-content penalty.
- **Clean URLs:** subfolders (consolidate authority), hub-and-spoke internal
  linking, breadcrumbs, XML sitemap, no orphan pages.
- **Per-page SEO:** unique `<title>` + meta description, canonical, OpenGraph,
  and JSON-LD schema (BreadcrumbList, ItemList, Place, Organization, WebSite).

## The free / paid line (this site is a funnel)

Free + indexable: project name, location, status, county/operator rollups.
Gated behind email/subscription: capacity history, parcel ownership,
interconnection status, document links, alerts, API. See the 🔒 panels and the
`#alerts` capture block — wire the form to your email tool (see below).

## To do before launch

1. **Connect the email form.** In `build.py`, `capture_block()` posts to a
   Formspree placeholder. Swap in your real endpoint (Formspree, ConvertKit,
   Beehiiv, or your own API).
2. **Set your real domain.** Edit `meta.base_url` in `data/projects.json`
   (used for canonical URLs and the sitemap).
3. **Turn off the sample banner.** Set `meta.is_sample_data` to `false` once
   real data is in.
4. **Point your connectors at `data/projects.json`.** Have the pipeline write
   this file; the site rebuilds from it.

## Deploy (free tiers)

- **Netlify / Cloudflare Pages / Vercel:** push to a Git repo, set build command
  `python3 build.py` and publish dir `dist/`. `netlify.toml` is included.
- **Or fully manual:** run `build.py` and upload `dist/` anywhere static.

## Adding data sources

Each project record supports: `id, name, operator, status, county, state,
capacity_mw, building_sqft, parcel, permit_id, permit_date, source, source_url,
lat, lng, summary`. Add fields as your connectors mature (interconnection queue
position, utility, EIA plant id, etc.) and surface them in `build_project_pages()`.
