# Backend image: FastAPI API and the background worker share it.
# Ubuntu 24.04 gives Python 3.12 and Tesseract 5.3 from the same, well-maintained package source
# (the same versions the test suite runs against).
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OMP_THREAD_LIMIT=1 \
    PATH=/opt/venv/bin:$PATH

# Tesseract OCR engine (+ English data), Python, and libglib for OpenCV.
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv tesseract-ocr tesseract-ocr-eng libglib2.0-0t64 curl ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && python3 -m venv /opt/venv

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app

# Run as a non-root user.
RUN useradd --create-home --uid 1001 appuser && mkdir -p /data/storage && chown -R appuser /data /app
USER appuser

ENV STORAGE_DIR=/data/storage
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --retries=5 CMD curl -fs http://localhost:8000/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
