# The robot finder (worker.py).  Build from the repository root, Team2429/ (scope2429_web/docker-compose.yml does this).
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY scope2429_robots/requirements.txt /tmp/requirements.txt
# onnxruntime, or onnxruntime-gpu[cuda,cudnn] for an NVIDIA card (docker-compose.gpu.yml): that one brings its own CUDA libraries
ARG ONNX=onnxruntime
RUN pip install --no-cache-dir -r /tmp/requirements.txt "${ONNX}"

# Deno: yt-dlp needs a JavaScript runtime for YouTube
RUN python -c "import io,urllib.request,zipfile; z=zipfile.ZipFile(io.BytesIO(urllib.request.urlopen('https://github.com/denoland/deno/releases/latest/download/deno-x86_64-unknown-linux-gnu.zip').read())); z.extract('deno','/usr/local/bin')" \
    && chmod 755 /usr/local/bin/deno && deno --version

COPY scope2429 /app/scope2429
COPY scope2429_robots /app/scope2429_robots
# the models and the videos being worked on live under HOME, on the jobs volume
ENV SCOPE2429_DIR=/app/scope2429 DATA_DIR=/data JOBS_DIR=/jobs HOME=/jobs/home PYTHONUNBUFFERED=1
RUN useradd --uid 1000 --no-create-home scope && chmod -R a+rX /app
USER scope
CMD ["python", "/app/scope2429_robots/worker.py"]
