# GridScope web (Astro)

The public site — an Astro static site that generates SEO pages (one per county,
operator, and project) plus an interactive clustered map. Replaces the old
hand-rolled `site/` generator.

## Develop (live editing)

```bash
cd web
npm install        # first time only
npm run dev        # → http://localhost:4321  (edits hot-reload instantly)
```

Edit anything under `src/` and the browser updates automatically:

- `src/pages/index.astro` — homepage (hero, stats, map, search, browse)
- `src/pages/data-centers/[county].astro` — one page per county
- `src/pages/operators/[operator].astro` — one page per operator
- `src/pages/projects/[id].astro` — one page per project
- `src/components/Layout.astro` — shared shell + SEO/meta/schema
- `src/styles/global.css` — design tokens & styling
- `public/app.js` — client map + search behavior

## Where the data comes from

`src/lib/data.ts` is the single data source:

- **Supabase** when `SUPABASE_URL` + `SUPABASE_ANON_KEY` are set (production).
- **Local snapshot** `src/data/projects.json` otherwise (so it runs with zero
  setup — this is what you're seeing in dev now).

### Wiring up Supabase (the "add data" layer)

1. Create a free project at https://supabase.com.
2. In Supabase → SQL editor, create the table the site reads:

   ```sql
   create table site_projects (
     id text primary key,
     name text, operator text, status text,
     county text, state text,
     capacity_mw numeric, building_sqft numeric,
     parcel text, permit_id text, permit_date text,
     source text, source_url text,
     lat numeric, lng numeric, summary text
   );
   alter table site_projects enable row level security;
   create policy "public read" on site_projects for select using (true);
   ```

3. Copy `.env.example` → `.env` and fill in `SUPABASE_URL` + `SUPABASE_ANON_KEY`
   (Supabase → Project Settings → API).
4. Load data into Supabase from your canonical pipeline. Two options:
   - Point your Python export at Supabase (it's just Postgres — use the Supabase
     connection string), or
   - Use the loader script (ask to scaffold `scripts/load_supabase.py`) which
     reads canonical `projects` and upserts into `site_projects` via the API.

Once set, `npm run dev` / `npm run build` read live from Supabase.

## Build & deploy

```bash
npm run build      # generates dist/ (static)  + sitemap
npm run preview    # serve the production build locally
```

Deploy on **Vercel** or **Netlify**: connect the repo, set the project root to
`web/`, add the `SITE_URL` / `SUPABASE_*` env vars. Both serve at a root domain,
so no base-path juggling. Pushes auto-redeploy.
