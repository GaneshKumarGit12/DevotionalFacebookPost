# Stage 1: Build React 19 + Tailwind v4 Frontend
FROM node:22-slim AS frontend-builder
WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# Stage 2: Low-Memory Python 3.12 (Debian Bookworm) FastAPI + Indic Noto Fonts
# Optimized for Render 512 MB instances (zero Chromium RAM bloat, glibc arena cap, 1-thread ONNX)
FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    EPHEMERAL_MEDIA_CLEANUP=true \
    LOW_MEMORY_MODE=true \
    MALLOC_ARENA_MAX=2 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1

WORKDIR /app

# Install minimal runtime libs (OpenCV/ONNX) and Indic/Unicode fonts (Devanagari, Telugu, Tamil, Latin)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libatomic1 \
    libglib2.0-0 \
    libgomp1 \
    libgl1 \
    fonts-noto-core \
    fonts-dejavu-core \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Python backend dependencies + lightweight Playwright Chromium Headless Shell
# (enables real Playwright Google Images & Bing Images search on Render 512 MB with minimal RAM)
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --upgrade pip \
    && pip install -r backend/requirements.txt \
    && playwright install --with-deps chromium-headless-shell \
    && rm -rf /var/lib/apt/lists/*

# Copy backend source & curated sample library (NO secrets, NO local DB)
COPY backend/app ./backend/app
COPY backend/media/library ./backend/media/library

# Create clean runtime media directories (temporary files auto-cleaned after publish)
RUN mkdir -p /app/backend/media/generated \
             /app/backend/media/tmp_refs \
             /app/backend/media/screenshots \
             /app/backend/media/fonts \
             /app/backend/media/frames

# Copy compiled React frontend bundle so FastAPI serves BOTH UI & API on one URL
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

WORKDIR /app/backend
EXPOSE 8000

# Single worker Uvicorn keeps RSS under ~100 MiB idle on Render 512 MB instances
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --limit-concurrency 32"]
