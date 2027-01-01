FROM node:22-alpine AS console
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BOTBRIDGE_DB=/data/state.sqlite3
WORKDIR /app
COPY pyproject.toml LICENSE README.md ./
COPY src/ src/
COPY --from=console /build/src/botbridge/static/ src/botbridge/static/
RUN pip install --no-cache-dir --disable-pip-version-check ".[server,redis]" \
    && mkdir /data && chown 10001:10001 /data
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health',timeout=3)"
CMD ["botbridge","serve","--host","0.0.0.0","--port","8000"]
