# Playwright's official image already contains Chromium and its system libraries.
# The tag must match the playwright version pinned in requirements.txt.
FROM mcr.microsoft.com/playwright/python:v1.49.0-jammy

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Smaller intermediate frames so ffmpeg fits in a small server's memory.
ENV UPSCALE=1620:2880 \
    OUTPUT_DIR=/app/output \
    HISTORY_FILE=/app/history.json \
    PYTHONUNBUFFERED=1

# One worker on purpose: job progress is kept in memory. Threads handle page requests.
CMD ["sh", "-c", "gunicorn -w 1 --threads 8 --timeout 120 -b 0.0.0.0:${PORT:-10000} app:app"]
