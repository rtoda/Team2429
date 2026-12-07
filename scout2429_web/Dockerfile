# Build from the repository root, Team2429/ (docker-compose.yml does this):   docker build -f scout2429_web/Dockerfile .
FROM python:3.12-slim

WORKDIR /app
COPY scout2429_web/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY scout2429_web /app/scout2429_web
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
RUN useradd --uid 1000 --no-create-home scout && mkdir -p /data && chown scout /data && chmod -R a+rX /app
USER scout
WORKDIR /app/scout2429_web
EXPOSE 8010
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/healthz')"
CMD ["uvicorn", "scout_web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8010", "--proxy-headers", "--forwarded-allow-ips", "*"]
