# Stage 1: Build React + TypeScript production SPA
FROM node:22-slim AS frontend-builder
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

# Stage 2: Production FastAPI + static SPA image (Render / Railway / Fly.io / HF Spaces)
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=1 \
    PORT=8000 \
    DATA_BACKEND=auto \
    USE_STUB_MODELS=true

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY config ./config
COPY eval ./eval
COPY alembic.ini ./
COPY --from=frontend-builder /frontend/dist ./frontend/dist

RUN uv pip install --no-cache "."

EXPOSE 8000

CMD ["sh", "-c", "uvicorn earnings_intel.api.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
