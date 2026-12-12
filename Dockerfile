# Stage 1: Build React 19 + Tailwind v4 Frontend
FROM node:22-slim AS frontend-builder
WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# Stage 2: Python 3.12 FastAPI + Playwright Chromium + Indic Noto Fonts
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    EPHEMERAL_MEDIA_CLEANUP=true

WORKDIR /app

# Install Indic & Unicode fonts (Devanagari, Telugu, Tamil, Latin) + minimal system libraries
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-noto-core \
    fonts-dejavu-core \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Python backend dependencies
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --upgrade pip && pip install -r backend/requirements.txt

# Install Playwright Chromium & required Linux OS libraries for server-side image discovery
RUN python -m playwright install chromium --with-deps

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

# Render injects $PORT automatically (defaults to 8000 locally)
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
