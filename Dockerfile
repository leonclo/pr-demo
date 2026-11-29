# syntax=docker/dockerfile:1
# The app's image. Local dev runs from .venv (see README); this is for a deployment.
#
# Stages: web (Vite build) -> build (venv with CPU-only torch, pruned) -> runtime (slim, copies only /venv and the app).
# The image carries no models and no secrets: the gated embedding model and the BM25 model are downloaded on the
# first start by `python -m app.cli ensure-models` into /models (mount a volume there), using HF_TOKEN from the
# runtime environment. Never pass the token as a build ARG: it would be stored in the image history.
# FIRM_DIR picks the firm (default firms/demo). The same image runs the web app (default CMD) and the embedding
# service (uvicorn app.embed_server:app).

FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build -- --outDir /static

FROM python:3.13-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PATH=/venv/bin:$PATH
RUN python -m venv /venv
COPY requirements.txt .
# CPU-only torch first (the default PyPI wheel pulls multi-GB CUDA libs), then the pinned rest.
RUN pip install --index-url https://download.pytorch.org/whl/cpu "$(grep -E '^torch==' requirements.txt)" \
 && pip install -r requirements.txt
# Prune what never runs in production: C++ headers/CMake files and bundled test suites.
RUN SP=/venv/lib/python3.13/site-packages \
 && rm -rf $SP/torch/include $SP/torch/share $SP/torch/test $SP/torch/testing/_internal/opinfo \
 && for p in numpy scipy sklearn sympy networkx pandas; do \
      [ -d $SP/$p ] && find $SP/$p -depth -type d -name tests -exec rm -rf {} + ; done; true

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH=/venv/bin:$PATH \
    HF_HOME=/models/hf FASTEMBED_CACHE_PATH=/models/fastembed \
    APP_ENV=production PORT=8000
WORKDIR /srv
COPY --from=build /venv /venv
# volume mount point for the downloaded models
RUN mkdir -p /models
COPY alembic.ini pyproject.toml ./
COPY alembic ./alembic
COPY firms ./firms
COPY app ./app
COPY --from=web /static ./app/static

EXPOSE 8000
# Every start: the models are downloaded into the /models volume if missing; `setup` migrates the database and
# loads and indexes the firm's data if its files changed (a no-op otherwise); then the server runs offline. Proxy
# headers so OAuth redirects and secure cookies see https.
CMD ["sh", "-c", "python -m app.cli ensure-models && HF_HUB_OFFLINE=1 python -m app.cli setup && HF_HUB_OFFLINE=1 exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
