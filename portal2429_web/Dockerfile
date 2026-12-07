FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY . /app/portal2429_web
RUN useradd --uid 1000 --no-create-home portal && chmod -R a+rX /app && mkdir -p /data && chown portal /data
USER portal
WORKDIR /app/portal2429_web
# the Manuals shelf keeps its files here: docker-compose.yml mounts a dataset on it
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data
EXPOSE 8030
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8030/healthz')"
CMD ["uvicorn", "portal_web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8030", "--proxy-headers", "--forwarded-allow-ips", "*"]
