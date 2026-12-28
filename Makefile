.PHONY: setup seed ingest serve dev-frontend build-frontend export-demo test lint eval migrate

setup:
	uv sync --all-extras
	cp -n .env.example .env || true

migrate:
	uv run alembic upgrade head

seed:
	uv run earnings-intel seed --config config/seed_tickers.yaml

ingest:
	uv run earnings-intel ingest --config config/seed_tickers.yaml

serve:
	uv run uvicorn earnings_intel.api.app:app --host 0.0.0.0 --port 8000 --reload

dev-frontend:
	npm --prefix frontend run dev

build-frontend:
	npm --prefix frontend run build

export-demo:
	uv run python scripts/export_static_demo.py

test:
	uv run pytest --cov=earnings_intel --cov-report=term-missing -m "not live_sec"

lint:
	uv run ruff check src tests eval
	uv run ruff format --check src tests eval
	uv run mypy src

eval:
	uv run python -m eval.run_eval --baseline eval/baseline.json --gate
	uv run python -m eval.ablations --out eval/report.md
