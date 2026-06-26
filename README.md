# DC Intel

Data center and power infrastructure intelligence platform.

It aggregates public records (county permits, rezoning filings, utility
interconnection queues, EIA data) into a normalized database, resolves them into
canonical projects, and publishes a programmatic-SEO public site.

## Pipeline at a glance

```
scrape ──► permits ──► resolve ──► companies + locations + projects ──► export ──► static site
(scrapers)  (raw,      (parcel-keyed   (canonical, deduped)            (JSON)    (SEO pages + map)
            source-     entity
            shaped)     resolution)
```

Two commands run the whole thing locally:

```bash
poetry run python scripts/run_scraper.py loudoun_permits   # scrape + auto-resolve to canonical projects
poetry run python scripts/export_site_data.py --build      # export canonical data + build the site
```

In CI, `.github/workflows/refresh.yml` runs this daily and deploys the site to
GitHub Pages. See **Public site** and **Continuous deployment** below.

Key components added on top of the scrapers:

- `src/resolution/entity_resolver.py` — groups permits by parcel into canonical
  `Project`/`Company`/`Location` rows (idempotent). Wired to run automatically
  after every scrape via `scripts/run_scraper.py`.
- `src/common/operators.py` — operator-name resolution (parcel owner → canonical).
- `src/common/loudoun_parcels.py` — parcel → centroid + owner geocoding (cached).
- `src/common/dc_keywords.py` — `is_substantive_dc_project()` precision filter on
  top of the high-recall DB flag.
- `scripts/export_site_data.py` — dumps canonical data to `site/data/projects.json`.
- `site/` — zero-dependency static-site generator (see `site/README.md`).

## Stack

- **Python 3.13** + **Poetry**
- **PostgreSQL 16** (Docker, local dev)
- **SQLAlchemy 2.0** (typed ORM) + **Alembic** (migrations)
- **psycopg 3** (Postgres driver)
- **Pydantic 2** for config + validation
- **structlog** for structured logging
- **httpx** + **tenacity** for resilient scrapers

## First-time setup

```bash
# 1. Install dependencies
poetry install

# 2. Copy env template and edit
cp .env.example .env
# → Open .env, paste your EIA API key (https://www.eia.gov/opendata/register.php)

# 3. Start Postgres + pgAdmin
docker compose up -d

# Wait ~5 seconds for Postgres to be ready, then verify
docker compose ps

# 4. Apply migrations (creates all tables)
poetry run alembic upgrade head

# 5. Verify the DB is set up
poetry run python -c "from src.common.db import engine; from sqlalchemy import inspect; print(inspect(engine).get_table_names())"
```

You should see: `['alembic_version', 'companies', 'locations', 'permits', 'power_plants', 'projects', 'source_runs']`

## Daily workflow

```bash
# Start services
docker compose up -d

# Open pgAdmin (browser): http://localhost:5050
#   email: admin@dcintel.local
#   password: admin
#   Add server:
#     host: postgres   (NOT localhost — from inside docker network)
#     port: 5432
#     user: dcintel
#     password: dcintel_local_dev
#     database: dcintel

# Run a scraper (once implemented)
poetry run python scripts/run_scraper.py eia_powerplants

# Drop into a REPL with the DB connected
poetry run ipython
>>> from src.common.db import get_session
>>> from src.common.models import Project
>>> with get_session() as s:
...     print(s.query(Project).count())
```

## Public site

The `site/` folder is a self-contained static-site generator (pure Python, no
deps) that turns canonical project data into SEO pages — one per county,
operator, and project — plus an interactive clustered map.

```bash
# After exporting data (scripts/export_site_data.py), build + preview:
cd site
python3 build.py
cd dist && python3 -m http.server 8000   # → http://localhost:8000
```

- Data contract: `site/data/projects.json` (written by `scripts/export_site_data.py`).
- Generated output: `site/dist/` (git-ignored).
- Hosting under a subpath (e.g. GitHub project Pages) is handled by the
  `BASE_PATH` / `BASE_URL` env vars; empty = served at root.
- Full details: `site/README.md`.

## Continuous deployment

`.github/workflows/refresh.yml` runs the pipeline daily (06:00 UTC) and on manual
dispatch, then deploys the site to GitHub Pages.

To activate:

1. **Settings → Pages → Source: GitHub Actions.**
2. *(optional)* add repo secrets:
   - `EIA_API_KEY` — enables the EIA power-plants scraper.
   - `DATABASE_URL` — a managed Postgres (Neon/Supabase/RDS) for **persistence**.
     Without it, each run uses a throwaway Postgres container: the published site
     is always fresh, but no history accumulates between runs.
3. **Actions → "Refresh & Deploy" → Run workflow** (or wait for the schedule).

## Schema changes

```bash
# 1. Edit src/common/models.py — add/change a column

# 2. Auto-generate a migration
poetry run alembic revision --autogenerate -m "describe your change"

# 3. REVIEW the generated file in alembic/versions/ — autogenerate is helpful but not infallible

# 4. Apply
poetry run alembic upgrade head

# Roll back one revision
poetry run alembic downgrade -1
```

## Project structure

```
src/
├── config.py              # Pydantic Settings — single source of truth
├── common/                # shared infrastructure
│   ├── db.py              # SQLAlchemy engine + session
│   ├── models.py          # all ORM models
│   ├── base_scraper.py    # (next) abstract scraper class
│   ├── entity_resolution.py
│   └── logging.py
├── scrapers/              # ONE folder per source (modularity)
│   ├── eia_powerplants/
│   └── loudoun_permits/
└── api/                   # (Phase 1) FastAPI
```

## Testing

```bash
poetry run pytest                    # all tests
poetry run pytest -v tests/test_models.py
poetry run ruff check .              # lint
poetry run ruff format .             # format
poetry run mypy src                  # type-check
```

## Tearing down

```bash
# Stop services
docker compose down

# Stop AND wipe the database (destructive!)
docker compose down -v
```
