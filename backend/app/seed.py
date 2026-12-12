from __future__ import annotations

import json
import re
from pathlib import Path
from sqlalchemy.orm import Session

from app.config import DATA_DIR, settings
from app.models import Deity, FbPage, Occasion, Setting, Template


def _load_json(filename: str):
    path = DATA_DIR / filename
    return json.loads(path.read_text(encoding="utf-8"))


def seed_database(db: Session) -> None:
    # 1. Seed Deities (upsert so additions in deities.json appear seamlessly)
    deities_data = _load_json("deities.json")
    for item in deities_data:
        existing = db.get(Deity, item["id"])
        if existing is None:
            db.add(
                Deity(
                    id=item["id"],
                    name=item["name"],
                    short_name=item.get("short_name", item["name"]),
                    category=item["category"],
                    filter_group=item.get("filter_group", "Other"),
                    iconography=item["iconography"],
                    palette=item.get("palette", "sky blue, gold, sacred white"),
                    mantra=item.get("mantra", "ॐ नमः"),
                    weekday=item.get("weekday", "Daily"),
                    hashtags_json=json.dumps(item.get("hashtags", []), ensure_ascii=False),
                    is_active=1,
                    allow_auto_schedule=item.get("allow_auto_schedule", 1),
                    sort_order=item.get("sort_order", 100),
                )
            )
        else:
            existing.name = item.get("name", existing.name)
            existing.sort_order = item.get("sort_order", existing.sort_order)
            existing.filter_group = item.get("filter_group", existing.filter_group)
            existing.short_name = item.get("short_name", existing.short_name)
            existing.iconography = item.get("iconography", existing.iconography)
            existing.palette = item.get("palette", existing.palette)
            existing.hashtags_json = json.dumps(item.get("hashtags", []), ensure_ascii=False)
            if "allow_auto_schedule" in item:
                existing.allow_auto_schedule = item["allow_auto_schedule"]

    # 2. Seed Occasions
    occasions_data = _load_json("occasions.json")
    for item in occasions_data:
        if db.get(Occasion, item["id"]) is None:
            db.add(
                Occasion(
                    id=item["id"],
                    name=item["name"],
                    tithi_or_date=item.get("tithi_or_date", ""),
                    hashtags_json=json.dumps(item.get("hashtags", []), ensure_ascii=False),
                    greeting=item.get("greeting", "Good Morning!"),
                    default_deity_id=item.get("default_deity_id", ""),
                    sort_order=item.get("sort_order", 100),
                )
            )

    # 3. Seed Templates (only if empty)
    if db.query(Template).count() == 0:
        tpl_payload = _load_json("templates.json")
        for lang, groups in tpl_payload.get("templates", {}).items():
            for kind, texts in groups.items():
                singular = kind.rstrip("s")
                if kind == "bodies":
                    singular = "body"
                for text in texts:
                    db.add(Template(category="general", language=lang, kind=singular, text=text))

    # 4. Seed Default Facebook Page from environment config (if none configured yet)
    if db.query(FbPage).count() == 0:
        page_url = settings.fb_default_page_url
        m = re.search(r"id=(\d+)", page_url)
        page_id = m.group(1) if m else "my_devotional_page"
        session_dir = str(settings.resolve_fb_session_dir())
        db.add(
            FbPage(
                page_id=page_id,
                page_name=settings.fb_default_page_name or "My Devotional Page",
                page_url=page_url,
                method="browser",
                session_dir=session_dir,
                access_token_enc="",
                is_default=1,
            )
        )

    # 5. Seed Default App Settings
    defaults = {
        "default_language": "Telugu",
        "default_style": "Traditional Tanjore",
        "default_size": "1080x1080",
        "default_watermark_text": "Devotional Post Studio",
        "include_ai_disclosure": "false",
        "auto_daily_enabled": "false",
        "auto_daily_hour": "6",
        "auto_daily_minute": "0",
        "fb_browser_session_dir": str(settings.resolve_fb_session_dir()),
    }
    for k, v in defaults.items():
        if db.get(Setting, k) is None:
            db.add(Setting(key=k, value=v))

    db.commit()

    # 6. Backfill 4-layer deduplication ledger from any historical generations not yet fingerprinted
    from app.config import GENERATED_DIR
    from app.models import ContentLedger, Generation
    from app.services.dedupe import record_in_ledger, validate_image_quality

    existing_gen_ids = {r[0] for r in db.query(ContentLedger.generation_id).all()}
    missing_gens = db.query(Generation).all()
    for g in missing_gens:
        if g.id in existing_gen_ids or not g.image_path:
            continue
        fp = GENERATED_DIR / Path(g.image_path).name
        if not fp.exists():
            continue
        try:
            q = validate_image_quality(fp)
            tags = json.loads(g.hashtags or "[]")
            record_in_ledger(
                db,
                generation_id=g.id,
                deity_id=g.deity_id,
                quality=q,
                caption=g.caption or "",
                hashtags=tags if isinstance(tags, list) else [],
                status="posted" if g.status == "posted" else ("rejected" if g.approval_status == "rejected" else "queued"),
            )
        except Exception:
            continue
