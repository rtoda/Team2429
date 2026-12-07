# Build from the repository root, Team2429/ (docker-compose.yml does this):   docker build -f gear2429_web/Dockerfile .
FROM python:3.12-slim

WORKDIR /app
# OpenCV (used by the receipt OCR) needs these two libraries, which the slim image leaves out
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY gear2429_web/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY gear2429_web /app/gear2429_web
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
RUN useradd --uid 1000 --no-create-home gear && mkdir -p /data && chown gear /data && chmod -R a+rX /app
USER gear
WORKDIR /app/gear2429_web
EXPOSE 8020
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8020/healthz')"
CMD ["uvicorn", "gear_web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8020", "--proxy-headers", "--forwarded-allow-ips", "*"]
