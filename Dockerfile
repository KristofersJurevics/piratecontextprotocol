FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PCP_DB_PATH=/data/pcp.db \
    PCP_HOST=0.0.0.0 \
    PCP_PORT=8765

RUN groupadd --gid 1000 pcp \
    && useradd --uid 1000 --gid 1000 --create-home --shell /usr/sbin/nologin pcp \
    && mkdir -p /app /data \
    && chown -R 1000:1000 /app /data

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir . \
    && chown -R 1000:1000 /app

USER 1000:1000

EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request, sys; r = urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=3); sys.exit(0 if r.status == 200 else 1)"

CMD ["pcp", "serve", "--host", "0.0.0.0", "--port", "8765"]
