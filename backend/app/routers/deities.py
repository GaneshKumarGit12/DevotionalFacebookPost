from __future__ import annotations

import json
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Deity, Occasion
from app.schemas import DeityOut, OccasionOut
from app.services.caption import get_supported_languages
from app.services.prompt_builder import SIZE_MAP, STYLE_ADDONS

router = APIRouter(prefix="/api", tags=["catalogue"])


def _to_deity_out(d: Deity) -> DeityOut:
    try:
        tags = json.loads(d.hashtags_json or "[]")
    except Exception:
        tags = []
    return DeityOut(
        id=d.id,
        name=d.name,
        short_name=d.short_name,
        category=d.category,
        filter_group=d.filter_group,
        iconography=d.iconography,
        palette=d.palette,
        mantra=d.mantra,
        weekday=d.weekday,
        hashtags=tags,
        sort_order=d.sort_order,
    )


@router.get("/deities", response_model=list[DeityOut])
def list_deities(
    category: str | None = Query(default=None),
    group: str | None = Query(default=None),
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    query = db.query(Deity).filter(Deity.is_active == 1)
    if category and category.lower() != "all":
        query = query.filter(Deity.category == category)
    if group and group.lower() != "all":
        query = query.filter(Deity.filter_group == group)
    items = query.order_by(Deity.sort_order.asc(), Deity.name.asc()).all()

    if q and q.strip():
        needle = q.strip().lower()
        items = [
            d
            for d in items
            if needle in d.name.lower()
            or needle in d.short_name.lower()
            or needle in d.category.lower()
            or needle in d.filter_group.lower()
            or needle in (d.hashtags_json or "").lower()
        ]
    return [_to_deity_out(d) for d in items]


@router.get("/occasions", response_model=list[OccasionOut])
def list_occasions(db: Session = Depends(get_db)):
    rows = db.query(Occasion).order_by(Occasion.sort_order.asc(), Occasion.name.asc()).all()
    out: list[OccasionOut] = []
    for o in rows:
        try:
            tags = json.loads(o.hashtags_json or "[]")
        except Exception:
            tags = []
        out.append(
            OccasionOut(
                id=o.id,
                name=o.name,
                tithi_or_date=o.tithi_or_date,
                hashtags=tags,
                greeting=o.greeting,
                default_deity_id=o.default_deity_id,
            )
        )
    return out


@router.get("/meta/options")
def get_studio_options():
    return {
        "styles": list(STYLE_ADDONS.keys()),
        "sizes": [
            {"value": "1080x1080", "label": "1080 × 1080"},
            {"value": "1080x1350", "label": "1080 × 1350 (Portrait)"},
            {"value": "1200x630", "label": "1200 × 630 (Landscape)"},
            {"value": "1080x1920", "label": "1080 × 1920 (Story)"},
        ],
        "languages": get_supported_languages(),
        "size_map": SIZE_MAP,
    }
