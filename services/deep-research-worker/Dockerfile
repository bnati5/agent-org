FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN apt-get update \
  && apt-get install -y --no-install-recommends git ca-certificates \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md uv.lock ./
COPY src ./src

RUN pip install --no-cache-dir uv==0.10.0 \
  && uv sync --frozen --no-dev

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PATH="/app/.venv/bin:${PATH}"

WORKDIR /app

COPY --from=builder /app/.venv ./.venv
COPY src ./src
COPY README.md pyproject.toml ./

RUN addgroup --system app \
  && adduser --system --ingroup app app

USER app

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8200/health', timeout=2)"

CMD ["uvicorn", "deep_research_worker.main:app", "--host", "0.0.0.0", "--port", "8200"]
