FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY notion_fix_bot ./notion_fix_bot

RUN pip install --no-cache-dir . \
    && addgroup --system --gid 10001 bot \
    && adduser --system --uid 10001 --ingroup bot --home /app bot \
    && mkdir -p /data \
    && chown bot:bot /data

USER bot

VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import sqlite3; db=sqlite3.connect('/data/notion_fix.db', timeout=5); result=db.execute('PRAGMA quick_check').fetchone(); db.close(); assert result == ('ok',), result"]

CMD ["notion-fix-bot"]
