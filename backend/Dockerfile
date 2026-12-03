FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# antiword: legacy .doc fallback; libarchive-tools (bsdtar) + unar: RAR decompression backends for `rarfile`
RUN apt-get update \
    && apt-get install -y --no-install-recommends antiword libarchive-tools unar \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd --system --uid 10001 --home /app appuser \
    && mkdir -p /data/storage && chown -R appuser /data /app
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
