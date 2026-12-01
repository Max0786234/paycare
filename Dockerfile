# PayCare — single deployable image (FastAPI API + worker + built React SPA + Tesseract).
# The container mirrors the repo layout (/app/backend, /app/data) so paths resolve identically.

# ---- frontend build ---------------------------------------------------------------------
FROM node:22-alpine AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npx vite build --outDir /app/web-dist --emptyOutDir

# ---- python base (deps + tesseract) -----------------------------------------------------
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend
COPY backend/pyproject.toml ./
# install dependencies first (cached layer) using a placeholder package
RUN mkdir paycare && touch paycare/__init__.py && pip install -e ".[dev]" && rm -rf paycare

# ---- runtime ----------------------------------------------------------------------------
FROM base AS runtime
COPY backend/paycare ./paycare
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./
COPY data /app/data
COPY --from=web /app/web-dist ./static
RUN useradd --create-home --uid 10001 paycare && chown -R paycare /app
USER paycare
ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && python -m paycare.seed --if-empty && uvicorn paycare.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers"]
