from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.config import GENERATED_DIR
from app.db import get_db
from app.models import Generation, Setting
from app.routers.generate import serialize_generation
from app.schemas import GenerationOut, GenerationUpdateRequest, SettingsUpdateRequest
from app.services.facebook import build_full_caption

router = APIRouter(prefix="/api", tags=["history-settings"])


@router.get("/generations", response_model=list[GenerationOut])
def list_generations(
    deity_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    q = db.query(Generation)
    if deity_id and deity_id != "all":
        q = q.filter(Generation.deity_id == deity_id)
    if status and status != "all":
        q = q.filter(Generation.status == status)
    rows = q.order_by(Generation.created_at.desc(), Generation.id.desc()).offset(offset).limit(limit).all()
    return [serialize_generation(g) for g in rows]


@router.get("/generations/{gen_id}", response_model=GenerationOut)
def get_generation(gen_id: int, db: Session = Depends(get_db)):
    gen = db.get(Generation, gen_id)
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")
    return serialize_generation(gen)


@router.patch("/generations/{gen_id}", response_model=GenerationOut)
def update_generation(gen_id: int, req: GenerationUpdateRequest, db: Session = Depends(get_db)):
    gen = db.get(Generation, gen_id)
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")
    if req.caption is not None:
        gen.caption = req.caption
    if req.hashtags is not None:
        gen.hashtags = json.dumps(req.hashtags, ensure_ascii=False)
    db.commit()
    db.refresh(gen)
    return serialize_generation(gen)


@router.delete("/generations/{gen_id}")
def delete_generation(gen_id: int, db: Session = Depends(get_db)):
    gen = db.get(Generation, gen_id)
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")
    img_name = Path(gen.image_path).name if gen.image_path else ""
    db.delete(gen)
    db.commit()
    if img_name:
        fp = GENERATED_DIR / img_name
        if fp.exists():
            try:
                fp.unlink()
            except Exception:
                pass
    return {"deleted": True}


@router.get("/generations/{gen_id}/export")
def export_generation_zip(gen_id: int, db: Session = Depends(get_db)):
    gen = db.get(Generation, gen_id)
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")
    img_path = GENERATED_DIR / Path(gen.image_path).name
    full_caption = build_full_caption(gen.caption, gen.hashtags)

    mem = io.BytesIO()
    with zipfile.ZipFile(mem, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        if img_path.exists():
            zf.write(img_path, arcname=f"{gen.deity_id}_devotional.jpg")
        zf.writestr("caption.txt", full_caption.encode("utf-8"))
    mem.seek(0)
    headers = {"Content-Disposition": f'attachment; filename="devotional_{gen.deity_id}_{gen.id}.zip"'}
    return StreamingResponse(mem, media_type="application/zip", headers=headers)


@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    rows = db.query(Setting).all()
    return {"values": {r.key: r.value for r in rows}}


@router.put("/settings")
def update_settings(req: SettingsUpdateRequest, db: Session = Depends(get_db)):
    for key, val in req.values.items():
        row = db.get(Setting, key)
        if row is None:
            db.add(Setting(key=key, value=str(val)))
        else:
            row.value = str(val)
    db.commit()
    rows = db.query(Setting).all()
    return {"values": {r.key: r.value for r in rows}}
