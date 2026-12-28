# Deployment & Free Hosting Guide

`earnings-intel` (`v0.2.0`) supports three deployment topologies—from **\$0 static hosting** on GitHub Pages to a **\$0 full-stack FastAPI + Postgres (`pgvector`)** deployment on Render + Neon/Supabase.

---

## Option 1: GitHub Pages Interactive Demo (Zero Backend Cost)

Already automated via [`.github/workflows/pages.yml`](../.github/workflows/pages.yml):
1. In GitHub repo **Settings → Pages → Build and deployment**, set **Source** to **GitHub Actions**.
2. Every push to `main` builds `frontend/` and publishes the live 5-workspace UI to:
   `https://futurehet.github.io/earnings-intel/`
3. When no live API URL is configured, the UI automatically runs in **Static Preview Mode** backed by `frontend/public/demo-data.json` (exported from the 10-company verified SEC EDGAR snapshot).

---

## Option 2: Full-Stack Single Container on Render Free Tier (FastAPI + React UI)

The multi-stage [`Dockerfile`](../Dockerfile) builds the React SPA and serves both `/` (UI) and `/v1/*` (FastAPI) from a single container, using [`render.yaml`](../render.yaml):

1. Go to **Render → New → Blueprint** and connect `FutureHet/earnings-intel`.
2. Render detects `render.yaml` and deploys the Docker service on the free tier.
3. With `DATA_BACKEND=auto` (default), the service starts immediately using the built-in 10-company SEC EDGAR `SnapshotStore`—even before you attach a Postgres database.

---

## Option 3: Connecting a Free Hosted Postgres + `pgvector` Database (Neon or Supabase)

Both **Neon** and **Supabase** offer free Postgres tiers with the `pgvector` extension preinstalled:

### Using Neon (Free Tier)
1. Create a free project at https://neon.tech and copy the connection string.
2. Enable `pgvector` once in the Neon SQL Editor:
   ```sql
   CREATE EXTENSION IF NOT EXISTS vector;
   ```
3. Format `DATABASE_URL` for `psycopg` v3:
   ```text
   postgresql+psycopg://<user>:<password>@<neon-host>/<dbname>?sslmode=require
   ```
4. Set `DATABASE_URL` and `SEC_USER_AGENT="Your Name your@email.com"` in your Render service environment variables (or local `.env`), then run migrations and seed:
   ```bash
   uv run alembic upgrade head
   uv run earnings-intel seed --config config/seed_tickers.yaml
   ```

### Using Supabase (Free Tier)
1. Create a free project at https://supabase.com → **Database → Extensions** → enable `vector`.
2. Copy the **Session Pooler** URI (port `5432`) and prefix it with `postgresql+psycopg://` + `?sslmode=require`.
3. Set `DATABASE_URL` and run `alembic upgrade head` + `earnings-intel seed`.

---

## Connecting GitHub Pages UI to a Live FastAPI Backend

If you host the frontend on GitHub Pages and the FastAPI backend on Render/Railway/Fly.io:
1. Set `CORS_ORIGINS=https://futurehet.github.io` on the FastAPI backend.
2. Add repository variable `VITE_API_BASE_URL=https://<your-render-service>.onrender.com` in GitHub Actions so the Pages build points straight to your live API.
