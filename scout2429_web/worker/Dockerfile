# The GPU video worker.  Build from the repository root, Team2429/ (docker-compose.yml does this, under the "gpu" profile).
# The ultralytics image already has PyTorch with CUDA and OpenCV; it is large (~8 GB), so it is not part of the default stack.
FROM ultralytics/ultralytics:latest

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
# yt-dlp is not pinned: YouTube changes break old versions.  RapidOCR reads bumper numbers (the same reader as training/ and
# Gear's receipts: small ONNX models in the package, nothing downloaded at run time).
RUN pip install --no-cache-dir yt-dlp[default] rapidocr-onnxruntime

# the desktop app's broadcast clock reader (webcast.clock_starts) lines the video up with the match
COPY scope2429/helpers /app/scope2429/helpers
COPY scout2429_web/worker /app/worker
ENV SCOPE2429_DIR=/app/scope2429 WORK_DIR=/work PYTHONUNBUFFERED=1
WORKDIR /app/worker
ENTRYPOINT ["python", "analyze.py"]
