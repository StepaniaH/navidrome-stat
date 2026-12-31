FROM python:3.11-slim AS builder

WORKDIR /app

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.lock .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.lock

FROM python:3.11-slim AS runner

ARG APP_VERSION=0.10.1
ENV APP_VERSION=${APP_VERSION}
ENV DATABASE_URL=/data/navidrome_stats.db
ENV APP_CONTAINER_DEFAULT_DB=/data/navidrome_stats.db

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

RUN useradd --create-home --uid 1000 appuser \
    && mkdir -p /data \
    && chown appuser:appuser /data

COPY --chown=appuser:appuser . .

EXPOSE 39421

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:39421/health')"

ENTRYPOINT ["python", "-m", "src.docker_entrypoint"]
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "39421", "--no-access-log"]
