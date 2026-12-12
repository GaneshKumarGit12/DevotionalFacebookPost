from __future__ import annotations

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app.config import MEDIA_DIR, PROJECT_ROOT, settings
from app.db import SessionLocal, init_db
from app.routers import batch, deities, facebook, generate, history
from app.seed import seed_database
from app.services.dedupe import reconcile_posted_history_and_ledger
from app.services.scheduler import start_scheduler, stop_scheduler


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        seed_database(db)
        reconcile_posted_history_and_ledger(db)
    finally:
        db.close()
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(
    title="Devotional Post Studio API",
    description="AI-assisted Indian devotional image, caption & Facebook Page automation studio",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(deities.router)
app.include_router(generate.router)
app.include_router(facebook.router)
app.include_router(history.router)
app.include_router(batch.router)

app.mount("/media", StaticFiles(directory=str(MEDIA_DIR)), name="media")


_FAVICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
    "<rect width='64' height='64' rx='16' fill='#0B6BCB'/>"
    "<text x='50%' y='54%' dominant-baseline='middle' text-anchor='middle' font-size='36' fill='#FFFFFF'>ॐ</text>"
    "</svg>"
)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(
        content=_FAVICON_SVG,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/health")
def health_check():
    from app.services.memory_guard import get_memory_stats

    mem = get_memory_stats()
    return {
        "status": "ok",
        "app": "Devotional Post Studio",
        "memory_mb": mem["rss_mb"],
        "peak_memory_mb": mem["peak_rss_mb"],
        "low_memory_mode": mem["low_memory_mode"],
        "ocr_loaded": mem["ocr_loaded"],
    }


@app.post("/api/health/gc")
def trigger_memory_reclaim():
    from app.services.memory_guard import reclaim_memory

    return {"reclaimed": True, **reclaim_memory("manual_health_gc", release_ocr=True)}


# Serve built frontend bundle when running in production unified mode
# Always serve index.html with no-store so browsers never reference stale hashed JS/CSS after rebuilds
_FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if _FRONTEND_DIST.exists():
    @app.get("/", include_in_schema=False)
    def serve_frontend_index():
        return FileResponse(
            _FRONTEND_DIST / "index.html",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
            },
        )

    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")
