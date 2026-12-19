# ArtFrame API. Build from the repository root:
#   docker build -f deploy/api.Dockerfile -t artframe-api .
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    ARTFRAME_ENV=production \
    ARTFRAME_MEDIA=/data/media \
    ARTFRAME_DB=/data/artframe.db
WORKDIR /srv/artframe/apps/api
COPY apps/api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/api/app ./app
COPY apps/api/media ./media
RUN useradd --system --uid 10001 --home /data artframe && mkdir -p /data/media && chown -R artframe /data
USER artframe
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=4).status==200 else 1)"
# One process on purpose: device WebSockets live in this process (see docs/deployment.md).
# Client IPs come from Caddy's X-Forwarded-For via ARTFRAME_TRUSTED_PROXY_HOPS=1, not uvicorn.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
     "--ws", "websockets", "--ws-max-size", "1048576", "--no-proxy-headers"]
