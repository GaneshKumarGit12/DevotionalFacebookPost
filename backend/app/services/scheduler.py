from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import signal
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import GENERATED_DIR, SCREENSHOTS_DIR
from app.db import SessionLocal
from app.models import ContentLedger, Deity, FbPage, Generation, Occasion, Post, Setting
from app.services.batch_engine import (
    IST,
    IST_WINDOW_END_HOUR,
    IST_WINDOW_END_MINUTE,
    IST_WINDOW_START_HOUR,
    IST_WINDOW_START_MINUTE,
    approve_and_schedule_generations,
    count_deities_with_unused_references,
    ensure_continuous_daily_queue,
    generate_unique_lord_batch,
    is_within_ist_window,
)
from app.services.caption import generate_caption_and_hashtags
from app.services.dedupe import (
    compute_ahash,
    compute_center_dhash,
    compute_dhash,
    compute_mirror_dhash,
    compute_sha256,
    hamming_distance_hex,
    is_image_already_posted,
    jaccard_similarity,
    normalize_tokens,
)
from app.services.facebook import publish_generation_to_facebook
from app.services.hashtags import build_hashtags

logger = logging.getLogger(__name__)

# Weekday auto-suggest map from Devotional.md 10.4 (Monday=0 .. Sunday=6)
WEEKDAY_SUGGESTIONS: dict[int, tuple[str, str]] = {
    0: ("shiva", "monday_shiva"),
    1: ("hanuman", "tuesday_hanuman"),
    2: ("ganesha", "wednesday_ganesha"),
    3: ("shirdi_sai", "thursday_sai"),
    4: ("lakshmi", "friday_lakshmi"),
    5: ("venkateswara", "saturday_shani"),
    6: ("surya", "sunday_surya"),
}

MIN_POST_SPACING_MINUTES = 45
POLL_INTERVAL_SECONDS = 30

STEP_DEFINITIONS: list[tuple[str, str]] = [
    ("select_post", "1. Select Scheduled Post & Validate Content"),
    ("check_pacing", "2. Verify Anti-Spam Pacing & Facebook Page Session"),
    ("open_browser", "3. Launch Microsoft Edge & Open Facebook Page"),
    ("upload_compose", "4. Upload Devotional Artwork & Insert Caption + Hashtags"),
    ("submit_post", "5. Submit Facebook Post & Handle Composer Dialogs"),
    ("verify_feed", "6. Verify Live Post on Page Feed & Capture Proof"),
]

scheduler = AsyncIOScheduler(timezone=timezone.utc)
_run_lock = asyncio.Lock()
_manual_task: asyncio.Task | None = None
_auto_cycle_task: asyncio.Task | None = None
_auto_cycle_wake_event = asyncio.Event()
_saw_active_window_this_run: bool = False
_shutdown_triggered: bool = False


def should_trigger_window_end_shutdown(
    *,
    auto_shutdown_enabled: bool,
    respect_ist_window: bool,
    saw_active_window: bool,
    is_active_now: bool,
    has_inflight_post: bool,
    has_inflight_download: bool,
) -> bool:
    """
    Safety gate for automatic server shutdown at active window end (e.g. 10:00 AM IST):
    - Only triggers if Auto-Terminate AND IST Window Guard are both enabled
    - Only triggers if this server run ACTUALLY operated during the active window
      (so launching the app during daytime for manual testing never self-terminates!)
    - Only triggers once outside the active window AND zero posts/downloads are in flight.
    """
    return (
        bool(auto_shutdown_enabled)
        and bool(respect_ist_window)
        and bool(saw_active_window)
        and not bool(is_active_now)
        and not bool(has_inflight_post)
        and not bool(has_inflight_download)
    )


def _trigger_graceful_server_shutdown(reason: str) -> None:
    """Flushes persisted Auto-Cycle state and gracefully terminates the uvicorn process."""
    global _shutdown_triggered
    if _shutdown_triggered:
        return
    _shutdown_triggered = True
    _save_auto_cycle_state()
    _monitor.log(reason)
    logger.info(reason)

    def _exit_process() -> None:
        import time

        time.sleep(2.5)
        try:
            os.kill(os.getpid(), signal.SIGTERM)
        except Exception:
            pass
        time.sleep(4.0)
        os._exit(0)

    threading.Thread(target=_exit_process, name="window-end-shutdown", daemon=True).start()


def _parse_hhmm(val: str | None, default_h: int, default_m: int) -> tuple[int, int]:
    if not val or ":" not in str(val):
        return default_h, default_m
    try:
        parts = str(val).strip().split(":")
        h = max(0, min(23, int(parts[0])))
        m = max(0, min(59, int(parts[1])))
        return h, m
    except Exception:
        return default_h, default_m


def _fmt_hhmm_12h(hour: int, minute: int) -> str:
    suffix = "AM" if hour < 12 else "PM"
    h12 = hour % 12
    if h12 == 0:
        h12 = 12
    return f"{h12}:{minute:02d} {suffix} IST"


def resolve_effective_ist_window(
    now_utc: datetime,
    *,
    normal_start_ist: str,
    normal_end_ist: str,
    override_date_ist: str = "",
    override_start_ist: str = "",
    override_end_ist: str = "",
) -> dict[str, Any]:
    """
    Resolves the active IST scheduler window for `now_utc`.
    - When a temporary single-day override is set (`override_date_ist` = YYYY-MM-DD,
      `override_start_ist`, `override_end_ist`), it is active ONLY on that IST calendar
      date BEFORE `override_end_ist`.
    - As soon as `override_end_ist` is reached on that date (or on any later date),
      `override_expired` becomes True and the effective window automatically reverts
      to the permanent normal schedule (default 10:00 PM IST – Next Day 10:00 AM IST).
    """
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    now_ist = now_utc.astimezone(IST)
    today_str = now_ist.strftime("%Y-%m-%d")
    now_mins = now_ist.hour * 60 + now_ist.minute

    nsh, nsm = _parse_hhmm(normal_start_ist, IST_WINDOW_START_HOUR, IST_WINDOW_START_MINUTE)
    neh, nem = _parse_hhmm(normal_end_ist, IST_WINDOW_END_HOUR, IST_WINDOW_END_MINUTE)

    ov_date = (override_date_ist or "").strip()
    ov_start = (override_start_ist or "").strip()
    ov_end = (override_end_ist or "").strip()

    use_override = False
    override_expired = False

    if ov_date and ov_start and ov_end:
        osh, osm = _parse_hhmm(ov_start, nsh, nsm)
        oeh, oem = _parse_hhmm(ov_end, neh, nem)
        ov_end_mins = oeh * 60 + oem
        if today_str == ov_date and now_mins < ov_end_mins:
            use_override = True
            sh, sm, eh, em = osh, osm, oeh, oem
        elif today_str > ov_date or (today_str == ov_date and now_mins >= ov_end_mins):
            override_expired = True
            sh, sm, eh, em = nsh, nsm, neh, nem
        else:
            # Future override date — still use normal schedule until that date arrives
            sh, sm, eh, em = nsh, nsm, neh, nem
    else:
        sh, sm, eh, em = nsh, nsm, neh, nem

    start_label = _fmt_hhmm_12h(sh, sm)
    end_label = _fmt_hhmm_12h(eh, em)
    if (sh * 60 + sm) > (eh * 60 + em):
        label = f"{start_label} – Next Day {end_label}"
    else:
        label = f"{start_label} – {end_label}"

    active_now = is_within_ist_window(now_utc, start_hour=sh, start_minute=sm, end_hour=eh, end_minute=em)

    target_ist = now_ist.replace(hour=sh, minute=sm, second=0, microsecond=0)
    if now_ist >= target_ist:
        target_ist += timedelta(days=1)

    return {
        "start_hour": sh,
        "start_minute": sm,
        "end_hour": eh,
        "end_minute": em,
        "start_ist": f"{sh:02d}:{sm:02d}",
        "end_ist": f"{eh:02d}:{em:02d}",
        "start_label": start_label,
        "end_label": end_label,
        "label": f"{label} (Today Only)" if use_override else label,
        "is_active_now": active_now,
        "is_override_active": use_override,
        "override_expired": override_expired,
        "next_start_utc": target_ist.astimezone(timezone.utc),
    }


def _get_effective_window(now_utc: datetime | None = None) -> dict[str, Any]:
    return resolve_effective_ist_window(
        now_utc or datetime.now(timezone.utc),
        normal_start_ist=_auto_cycle.window_start_ist,
        normal_end_ist=_auto_cycle.window_end_ist,
        override_date_ist=_auto_cycle.override_date_ist,
        override_start_ist=_auto_cycle.override_start_ist,
        override_end_ist=_auto_cycle.override_end_ist,
    )


def _get_window_bounds(now_utc: datetime | None = None) -> tuple[int, int, int, int]:
    eff = _get_effective_window(now_utc)
    return eff["start_hour"], eff["start_minute"], eff["end_hour"], eff["end_minute"]


def _get_window_display_label(now_utc: datetime | None = None) -> str:
    return _get_effective_window(now_utc)["label"]


def _get_next_ist_window_start(now_utc: datetime) -> datetime:
    """Returns the next active window start timestamp (respecting any active today-only override) in UTC."""
    return _get_effective_window(now_utc)["next_start_utc"]


def _get_next_ist_day_start(now_utc: datetime) -> datetime:
    """Backwards-compatible alias for the next active IST scheduler window start."""
    return _get_next_ist_window_start(now_utc)


@dataclass
class AutoCycleState:
    enabled: bool = False
    status: str = "idle"  # idle | posting | waiting_delay | regenerating | paused_night | paused_daily_cap | stopped
    cycle_number: int = 1
    batch_size: int = 10
    posted_in_cycle: int = 0
    total_posted_auto: int = 0
    pacing_minutes: int = 5
    daily_post_cap: int = 10  # 0 = unlimited; default 10/day for Facebook Page safety
    respect_ist_window: bool = True
    auto_shutdown_at_window_end: bool = True
    window_start_ist: str = f"{IST_WINDOW_START_HOUR:02d}:{IST_WINDOW_START_MINUTE:02d}"
    window_end_ist: str = f"{IST_WINDOW_END_HOUR:02d}:{IST_WINDOW_END_MINUTE:02d}"
    override_date_ist: str = ""
    override_start_ist: str = ""
    override_end_ist: str = ""
    auto_regenerate: bool = True
    language: str = "Telugu"
    size: str = "1080x1350"
    page_id: int = 1
    next_post_at_utc: datetime | None = None
    note: str = "Auto-Cycle is idle. Active window: 10:00 PM IST – Next Day 10:00 AM IST."
    started_at_ist: str = ""

    def to_persist_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "cycle_number": self.cycle_number,
            "batch_size": self.batch_size,
            "posted_in_cycle": self.posted_in_cycle,
            "total_posted_auto": self.total_posted_auto,
            "pacing_minutes": self.pacing_minutes,
            "daily_post_cap": self.daily_post_cap,
            "respect_ist_window": self.respect_ist_window,
            "auto_shutdown_at_window_end": self.auto_shutdown_at_window_end,
            "window_start_ist": self.window_start_ist,
            "window_end_ist": self.window_end_ist,
            "override_date_ist": self.override_date_ist,
            "override_start_ist": self.override_start_ist,
            "override_end_ist": self.override_end_ist,
            "auto_regenerate": self.auto_regenerate,
            "language": self.language,
            "size": self.size,
            "page_id": self.page_id,
            "started_at_ist": self.started_at_ist,
        }

    def to_dict(self) -> dict[str, Any]:
        now_utc = datetime.now(timezone.utc)
        rem_sec = 0
        cd_text = ""
        next_ist = ""
        eff = resolve_effective_ist_window(
            now_utc,
            normal_start_ist=self.window_start_ist,
            normal_end_ist=self.window_end_ist,
            override_date_ist=self.override_date_ist,
            override_start_ist=self.override_start_ist,
            override_end_ist=self.override_end_ist,
        )
        start_label = eff["start_label"]
        win_label = eff["label"]
        win_active_now = eff["is_active_now"]

        if self.status == "paused_daily_cap":
            resume_utc = _get_next_ist_window_start(now_utc)
            next_ist = _fmt_ist(resume_utc)
            rem_sec = max(0, int((resume_utc - now_utc).total_seconds()))
            hrs, rem_m = divmod(rem_sec // 60, 60)
            cd_text = f"Cap Reached (Resumes {start_label} • in {hrs}h {rem_m}m)"
        elif self.status == "paused_night":
            resume_utc = _get_next_ist_window_start(now_utc)
            next_ist = _fmt_ist(resume_utc)
            rem_sec = max(0, int((resume_utc - now_utc).total_seconds()))
            hrs, rem_m = divmod(rem_sec // 60, 60)
            cd_text = f"Outside Window (Resumes {start_label} • in {hrs}h {rem_m}m)"
        elif self.status == "posting":
            cd_text = "Posting now..."
        elif self.status == "regenerating":
            cd_text = "Regenerating..."
        elif self.status == "waiting_delay" and self.next_post_at_utc is not None:
            next_ist = _fmt_ist(self.next_post_at_utc)
            rem_sec = max(0, int((self.next_post_at_utc - now_utc).total_seconds()))
            if rem_sec > 0:
                mins, secs = divmod(rem_sec, 60)
                if mins >= 60:
                    hrs, rm = divmod(mins, 60)
                    cd_text = f"{hrs}h {rm}m {secs:02d}s"
                else:
                    cd_text = f"{mins}m {secs:02d}s"
            else:
                cd_text = "Starting..."
        elif self.next_post_at_utc is not None:
            next_ist = _fmt_ist(self.next_post_at_utc)
            rem_sec = max(0, int((self.next_post_at_utc - now_utc).total_seconds()))
            if rem_sec > 0:
                mins, secs = divmod(rem_sec, 60)
                cd_text = f"{mins}m {secs:02d}s"

        return {
            "enabled": self.enabled,
            "status": self.status,
            "cycle_number": self.cycle_number,
            "batch_size": self.batch_size,
            "posted_in_cycle": self.posted_in_cycle,
            "total_posted_auto": self.total_posted_auto,
            "pacing_minutes": self.pacing_minutes,
            "daily_post_cap": self.daily_post_cap,
            "respect_ist_window": self.respect_ist_window,
            "auto_shutdown_at_window_end": self.auto_shutdown_at_window_end,
            "window_start_ist": eff["start_ist"],
            "window_end_ist": eff["end_ist"],
            "normal_window_start_ist": self.window_start_ist,
            "normal_window_end_ist": self.window_end_ist,
            "override_date_ist": self.override_date_ist,
            "override_start_ist": self.override_start_ist,
            "override_end_ist": self.override_end_ist,
            "override_active": eff["is_override_active"],
            "window_label": win_label,
            "window_active_now": win_active_now,
            "auto_regenerate": self.auto_regenerate,
            "language": self.language,
            "size": self.size,
            "page_id": self.page_id,
            "next_post_at_ist": next_ist,
            "delay_remaining_seconds": rem_sec,
            "delay_countdown_text": cd_text,
            "note": self.note,
            "started_at_ist": self.started_at_ist,
        }


_auto_cycle = AutoCycleState()


def _save_auto_cycle_state() -> None:
    db = SessionLocal()
    try:
        payload = json.dumps(_auto_cycle.to_persist_dict(), ensure_ascii=False)
        row = db.get(Setting, "auto_cycle_state_json")
        if row is None:
            db.add(Setting(key="auto_cycle_state_json", value=payload))
        else:
            row.value = payload
        db.commit()
    except Exception as exc:
        logger.warning("Could not persist Auto-Cycle state: %s", exc)
    finally:
        db.close()


def _load_auto_cycle_state() -> bool:
    """Restores persisted Auto-Cycle settings/counters from SQLite; returns True if enabled."""
    db = SessionLocal()
    try:
        row = db.get(Setting, "auto_cycle_state_json")
        if not row or not row.value:
            return False
        data = json.loads(row.value)
        if not isinstance(data, dict):
            return False
        _auto_cycle.enabled = bool(data.get("enabled", False))
        _auto_cycle.cycle_number = max(1, int(data.get("cycle_number", 1)))
        _auto_cycle.batch_size = max(1, min(15, int(data.get("batch_size", 10))))
        _auto_cycle.posted_in_cycle = max(0, int(data.get("posted_in_cycle", 0)))
        _auto_cycle.total_posted_auto = max(0, int(data.get("total_posted_auto", 0)))
        _auto_cycle.pacing_minutes = max(5, min(120, int(data.get("pacing_minutes", 30))))
        _auto_cycle.daily_post_cap = max(0, min(50, int(data.get("daily_post_cap", 10))))
        _auto_cycle.respect_ist_window = bool(data.get("respect_ist_window", True))
        _auto_cycle.auto_shutdown_at_window_end = bool(data.get("auto_shutdown_at_window_end", True))
        sh, sm = _parse_hhmm(data.get("window_start_ist"), IST_WINDOW_START_HOUR, IST_WINDOW_START_MINUTE)
        eh, em = _parse_hhmm(data.get("window_end_ist"), IST_WINDOW_END_HOUR, IST_WINDOW_END_MINUTE)
        _auto_cycle.window_start_ist = f"{sh:02d}:{sm:02d}"
        _auto_cycle.window_end_ist = f"{eh:02d}:{em:02d}"
        _auto_cycle.override_date_ist = str(data.get("override_date_ist", "") or "").strip()
        _auto_cycle.override_start_ist = str(data.get("override_start_ist", "") or "").strip()
        _auto_cycle.override_end_ist = str(data.get("override_end_ist", "") or "").strip()
        _auto_cycle.auto_regenerate = bool(data.get("auto_regenerate", True))
        _auto_cycle.language = str(data.get("language", "Telugu"))
        _auto_cycle.size = str(data.get("size", "1080x1350"))
        _auto_cycle.page_id = int(data.get("page_id", 1))
        _auto_cycle.started_at_ist = str(data.get("started_at_ist", ""))
        return _auto_cycle.enabled
    except Exception as exc:
        logger.warning("Could not load Auto-Cycle state: %s", exc)
        return False
    finally:
        db.close()


def _fmt_ist(dt: datetime | None) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%d %b %Y, %I:%M:%S %p IST")


def _fmt_ist_short(dt: datetime | None) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%I:%M:%S %p IST")


def _fmt_countdown(target_utc: datetime, now_utc: datetime) -> tuple[str, bool]:
    if target_utc.tzinfo is None:
        target_utc = target_utc.replace(tzinfo=timezone.utc)
    delta_sec = int((target_utc - now_utc).total_seconds())
    if delta_sec <= 0:
        return "DUE NOW", True
    mins = delta_sec // 60
    if mins < 60:
        return f"in {mins}m {delta_sec % 60}s", False
    hrs = mins // 60
    rem_m = mins % 60
    if hrs < 24:
        return f"in {hrs}h {rem_m}m", False
    days = hrs // 24
    return f"in {days}d {hrs % 24}h", False


def _fresh_steps() -> list[dict[str, str]]:
    return [
        {"key": k, "label": lbl, "status": "pending", "detail": "", "updated_at": ""}
        for k, lbl in STEP_DEFINITIONS
    ]


@dataclass
class SchedulerMonitorState:
    poll_count: int = 0
    last_poll_utc: datetime | None = None
    last_poll_note: str = "Waiting for first scheduler heartbeat..."
    run_status: str = "idle"  # idle | running | completed | deferred | failed
    run_trigger: str = ""  # auto_scheduler | manual_run_now | manual_check_due
    run_post_id: int | None = None
    run_deity_name: str = ""
    run_page_name: str = ""
    run_image_url: str = ""
    run_started_ist: str = ""
    run_finished_ist: str = ""
    run_error: str = ""
    steps: list[dict[str, str]] = field(default_factory=_fresh_steps)
    completed_post: dict[str, Any] | None = None
    recent_runs: list[dict[str, Any]] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)

    def log(self, msg: str) -> None:
        ts = datetime.now(IST).strftime("%I:%M:%S %p")
        self.logs.append(f"[{ts}] {msg}")
        if len(self.logs) > 60:
            self.logs = self.logs[-60:]
        logger.info("[Scheduler] %s", msg)

    def set_step(self, step_key: str, status: str, detail: str = "") -> None:
        ts = datetime.now(IST).strftime("%I:%M:%S %p")
        for st in self.steps:
            if st["key"] == step_key:
                st["status"] = status
                if detail:
                    st["detail"] = detail
                st["updated_at"] = ts
                break
        if detail:
            self.log(f"{step_key}: {detail}")


_monitor = SchedulerMonitorState()


def _serialize_completed_post(db, post: Post, gen: Generation | None, fb_page: FbPage | None) -> dict[str, Any]:
    deity = db.get(Deity, gen.deity_id) if gen else None
    tags: list[str] = []
    if gen and gen.hashtags:
        try:
            tags = json.loads(gen.hashtags)
        except Exception:
            tags = []
    img_name = Path(gen.image_path).name if (gen and gen.image_path) else ""
    img_exists = bool(img_name and (GENERATED_DIR / img_name).exists())
    proof_name = Path(post.proof_screenshot).name if post.proof_screenshot else ""
    proof_exists = bool(proof_name and (SCREENSHOTS_DIR / proof_name).exists())
    fb_post_id = post.fb_post_id or ""
    direct_post_url = (
        f"https://www.facebook.com/{fb_post_id}"
        if fb_post_id and "_" in fb_post_id
        else (fb_page.page_url if fb_page else "")
    )
    return {
        "post_id": post.id,
        "generation_id": post.generation_id,
        "deity_id": gen.deity_id if gen else "",
        "deity_name": deity.name if deity else (gen.deity_id if gen else "Hindu Deity"),
        "page_name": fb_page.page_name if fb_page else "Facebook Page",
        "page_url": direct_post_url,
        "caption": gen.caption if gen else "",
        "hashtags": tags,
        "image_url": f"/media/generated/{img_name}" if img_exists else "",
        "fb_post_id": fb_post_id,
        "proof_screenshot_url": f"/media/screenshots/{proof_name}" if proof_exists else "",
        "verified_in_feed": bool(post.verified_in_feed),
        "verification_note": post.verification_note or "",
        "posted_at_ist": _fmt_ist(post.posted_at),
        "status": post.status,
    }


async def _execute_scheduled_post(
    db,
    post: Post,
    *,
    trigger: str,
    bypass_spacing: bool = False,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    gen = db.get(Generation, post.generation_id)
    fb_page = db.get(FbPage, post.fb_page_id)
    deity = db.get(Deity, gen.deity_id) if gen else None
    deity_name = deity.name if deity else (gen.deity_id if gen else f"Post #{post.id}")
    page_name = fb_page.page_name if fb_page else "Facebook Page"
    img_name = Path(gen.image_path).name if (gen and gen.image_path) else ""

    _monitor.run_status = "running"
    _monitor.run_trigger = trigger
    _monitor.run_post_id = post.id
    _monitor.run_deity_name = deity_name
    _monitor.run_page_name = page_name
    _monitor.run_image_url = f"/media/generated/{img_name}" if img_name else ""
    _monitor.run_started_ist = _fmt_ist(now)
    _monitor.run_finished_ist = ""
    _monitor.run_error = ""
    _monitor.steps = _fresh_steps()

    _monitor.set_step("select_post", "active", f"Selected scheduled post #{post.id} ({deity_name}) for {page_name}")

    if not gen or not fb_page:
        err = "Missing generation or Facebook page configuration."
        post.status = "failed"
        post.error = err
        db.commit()
        _monitor.set_step("select_post", "failed", err)
        _monitor.run_status = "failed"
        _monitor.run_error = err
        _monitor.run_finished_ist = _fmt_ist(datetime.now(timezone.utc))
        return {"status": "failed", "error": err}

    if gen.approval_status == "rejected":
        post.status = "cancelled"
        db.commit()
        _monitor.set_step("select_post", "failed", "Post was rejected and cancelled.")
        _monitor.run_status = "failed"
        _monitor.run_finished_ist = _fmt_ist(datetime.now(timezone.utc))
        return {"status": "cancelled"}

    # Strict Pre-Publish Zero-Duplicate Image, Unique Caption & >=12 Viral Hashtags Guard
    from PIL import Image as PilImage

    img_file = GENERATED_DIR / Path(gen.image_path).name if gen.image_path else None
    posted_ledger = db.query(ContentLedger).filter(ContentLedger.status == "posted").all()
    gen_ledger = db.query(ContentLedger).filter(ContentLedger.generation_id == gen.id).first()
    if img_file and img_file.exists():
        raw_img = img_file.read_bytes()
        img_sha = compute_sha256(raw_img)
        with PilImage.open(img_file) as im_chk:
            rgb_chk = im_chk.convert("RGB")
            img_dh = compute_dhash(rgb_chk)
            img_ah = compute_ahash(rgb_chk)
            img_mdh = compute_mirror_dhash(rgb_chk)
            img_cdh = compute_center_dhash(rgb_chk)
        already_posted, dup_reason = is_image_already_posted(
            db,
            sha256=img_sha,
            dhash=img_dh,
            ahash=img_ah,
            mirror_dhash=img_mdh,
            center_dhash=img_cdh,
            source_ref_sha256=gen_ledger.source_ref_sha256 if gen_ledger else "",
            source_ref_path=gen_ledger.source_ref_path if gen_ledger else "",
            generation_id=gen.id,
        )
        if already_posted:
            dup_msg = (
                f"Blocked duplicate image on #{post.id} ({deity_name}) — {dup_reason} "
                f"Cancelled cleanly to protect strict deduplication."
            )
            post.status = "cancelled"
            post.error = dup_msg
            gen.approval_status = "rejected"
            if gen_ledger and gen_ledger.status != "posted":
                gen_ledger.status = "cancelled"
            db.commit()
            _monitor.set_step("select_post", "failed", dup_msg)
            _monitor.log(dup_msg)
            _monitor.run_status = "deferred"
            _monitor.run_finished_ist = _fmt_ist(datetime.now(timezone.utc))
            return {"status": "duplicate_skipped", "detail": dup_msg}

        # Strict Pre-Publish Zero-Text & Zero-Watermark Guard (blocks ANY watermark or embedded text before Edge opens!)
        from app.services.watermark_guard import detect_image_text_or_watermark

        wm_clean, wm_reason, _ = detect_image_text_or_watermark(img_file)
        if not wm_clean:
            wm_msg = (
                f"Blocked watermarked/text image on #{post.id} ({deity_name}) — {wm_reason}. "
                f"Cancelled cleanly to enforce zero-text devotional image quality."
            )
            post.status = "cancelled"
            post.error = wm_msg
            gen.approval_status = "rejected"
            if gen_ledger and gen_ledger.status != "posted":
                gen_ledger.status = "cancelled"
            db.commit()
            _monitor.set_step("select_post", "failed", wm_msg)
            _monitor.log(wm_msg)
            _monitor.run_status = "deferred"
            _monitor.run_finished_ist = _fmt_ist(datetime.now(timezone.utc))
            return {"status": "watermark_skipped", "detail": wm_msg}

    # Ensure caption has ZERO Day/Date/Time, is distinct from all posted captions,
    # and uses fresh deity-specific spiritual hashtags (no generic/repetitive spam tags!)
    from app.services.compliance import has_day_date_or_time
    from app.services.hashtags import BLOCKED_GENERIC_OR_TIME_TAGS

    cur_tokens = normalize_tokens(gen.caption or "")
    cap_is_dup = any(
        jaccard_similarity(cur_tokens, normalize_tokens(r.caption_text or "")) >= 0.78
        for r in posted_ledger
        if r.caption_text
    )
    cap_has_time = has_day_date_or_time(gen.caption or "")
    try:
        cur_tags = json.loads(gen.hashtags or "[]")
    except Exception:
        cur_tags = []

    has_blocked_tags = any(str(t).strip().lower() in BLOCKED_GENERIC_OR_TIME_TAGS for t in cur_tags)
    recent_tag_set: set[str] = set()
    for r in posted_ledger[-5:]:
        try:
            for t in json.loads(r.hashtags_json or "[]"):
                recent_tag_set.add(str(t).strip().lower())
        except Exception:
            pass

    if (cap_is_dup or cap_has_time or has_blocked_tags or len(cur_tags) < 12) and deity is not None:
        occ = db.get(Occasion, gen.occasion_id) if gen.occasion_id else None
        if cap_is_dup or cap_has_time:
            for _ in range(5):
                new_cap, new_tags = await generate_caption_and_hashtags(
                    deity=deity,
                    occasion=occ,
                    language=gen.language or "Telugu",
                    mode="template",
                    hashtag_count=13,
                    recent_hashtags=recent_tag_set,
                )
                nt = normalize_tokens(new_cap)
                if not any(jaccard_similarity(nt, normalize_tokens(r.caption_text or "")) >= 0.72 for r in posted_ledger if r.caption_text):
                    gen.caption = new_cap
                    cur_tags = new_tags
                    break
        if has_blocked_tags or len(cur_tags) < 12:
            cur_tags = build_hashtags(
                deity=deity,
                occasion=occ,
                count=13,
                shuffle=True,
                avoid_tags=recent_tag_set,
            )
        gen.hashtags = json.dumps(cur_tags, ensure_ascii=False)
        db.commit()

    _monitor.set_step(
        "select_post",
        "done",
        f"Validated #{post.id} • {deity_name} (10/10 auto-approval passed: zero-watermark, zero-text, zero-duplicate, timeless caption, {len(cur_tags)} deity hashtags)",
    )

    # Step 2: Check Meta anti-spam pacing (45m gap on automatic runs; bypassed when user explicitly clicks Run Now)
    _monitor.set_step("check_pacing", "active", f"Checking Meta anti-spam spacing on {page_name}...")
    recent_cutoff_naive = (now - timedelta(minutes=MIN_POST_SPACING_MINUTES)).replace(tzinfo=None)
    recent_posted = (
        db.query(Post)
        .filter(
            Post.fb_page_id == fb_page.id,
            Post.status == "posted",
            Post.posted_at.isnot(None),
            Post.posted_at >= recent_cutoff_naive,
        )
        .order_by(Post.posted_at.desc())
        .first()
    )
    if recent_posted is not None and not bypass_spacing:
        msg = (
            f"Deferred #{post.id} ({deity_name}) for Meta anti-spam pacing "
            f"(last post at {_fmt_ist_short(recent_posted.posted_at)}; min {MIN_POST_SPACING_MINUTES}m gap). "
            f"Click 'Start Schedule Run Now' to override immediately."
        )
        _monitor.set_step("check_pacing", "done", msg)
        _monitor.run_status = "deferred"
        _monitor.run_finished_ist = _fmt_ist(datetime.now(timezone.utc))
        return {"status": "deferred", "detail": msg}

    pacing_msg = (
        f"Manual run approved by user — proceeding immediately to {page_name}"
        if bypass_spacing
        else f"Spacing verified (>= {MIN_POST_SPACING_MINUTES}m gap) • Ready to publish to {page_name}"
    )
    _monitor.set_step("check_pacing", "done", pacing_msg)

    # Steps 3–6: Execute real Playwright Edge / Graph API publishing with live step updates
    prior_post_error = str(post.error or "")
    try:
        published = await publish_generation_to_facebook(
            db,
            gen,
            fb_page,
            post_record=post,
            on_step=_monitor.set_step,
        )
        # Ensure all 6 steps show done cleanly
        for st in _monitor.steps:
            if st["status"] in ("pending", "active"):
                st["status"] = "done"

        completed_snap = _serialize_completed_post(db, published, gen, fb_page)
        _monitor.completed_post = completed_snap
        _monitor.run_status = "completed"
        _monitor.run_finished_ist = _fmt_ist(datetime.now(timezone.utc))
        _monitor.log(
            f"COMPLETED Facebook post #{published.id} ({deity_name}) -> {published.fb_post_id} "
            f"(verified={bool(published.verified_in_feed)})"
        )
        _monitor.recent_runs.insert(
            0,
            {
                "post_id": published.id,
                "deity_name": deity_name,
                "page_name": page_name,
                "trigger": trigger,
                "status": "completed",
                "verified_in_feed": bool(published.verified_in_feed),
                "fb_post_id": published.fb_post_id or "",
                "proof_screenshot_url": completed_snap["proof_screenshot_url"],
                "image_url": completed_snap["image_url"],
                "finished_at_ist": _monitor.run_finished_ist,
            },
        )
        _monitor.recent_runs = _monitor.recent_runs[:10]
        return {"status": "completed", "post": completed_snap}
    except Exception as exc:
        import re

        err_str = str(exc).strip() or f"{type(exc).__name__}: {exc!r}"
        transient_tokens = (
            "ERR_INTERNET_DISCONNECTED",
            "ERR_NETWORK_CHANGED",
            "ERR_CONNECTION_RESET",
            "ERR_NAME_NOT_RESOLVED",
            "ERR_TIMED_OUT",
            "Timeout",
            "Target page, context or browser has been closed",
            "did not finish submitting",
            "currently offline",
            "facebook offline",
            "couldn't post",
            "unable to post",
            "not clickable",
        )
        is_transient = any(tok.lower() in err_str.lower() for tok in transient_tokens)
        m_retry = re.search(r"\[Retry\s+(\d+)/3\]", prior_post_error)
        prev_retries = int(m_retry.group(1)) if m_retry else 0

        if is_transient and prev_retries < 3:
            next_retry = prev_retries + 1
            retry_at = (datetime.now(timezone.utc) + timedelta(minutes=5)).replace(tzinfo=None)
            post.status = "scheduled"
            post.scheduled_at = retry_at
            post.error = f"[Retry {next_retry}/3] {err_str[:420]}"
            gen.status = "scheduled"
            db.commit()
            for st in _monitor.steps:
                if st["status"] == "active":
                    st["status"] = "failed"
                    st["detail"] = f"Transient error (auto-retrying {next_retry}/3 in 5m): {err_str[:180]}"
                    break
            _monitor.run_status = "deferred"
            _monitor.run_error = f"[Retry {next_retry}/3] {err_str[:220]}"
            _monitor.run_finished_ist = _fmt_ist(datetime.now(timezone.utc))
            _monitor.log(
                f"TRANSIENT ERROR on #{post.id} ({deity_name}) — re-queued for automatic Retry {next_retry}/3 in 5m: {err_str[:160]}"
            )
            return {"status": "transient_retry", "error": err_str, "retry_count": next_retry}

        for st in _monitor.steps:
            if st["status"] == "active":
                st["status"] = "failed"
                st["detail"] = err_str
                break
        _monitor.run_status = "failed"
        _monitor.run_error = err_str
        _monitor.run_finished_ist = _fmt_ist(datetime.now(timezone.utc))
        _monitor.log(f"FAILED scheduled post #{post.id} ({deity_name}): {err_str}")
        _monitor.recent_runs.insert(
            0,
            {
                "post_id": post.id,
                "deity_name": deity_name,
                "page_name": page_name,
                "trigger": trigger,
                "status": "failed",
                "error": err_str,
                "image_url": _monitor.run_image_url,
                "finished_at_ist": _monitor.run_finished_ist,
            },
        )
        _monitor.recent_runs = _monitor.recent_runs[:10]
        return {"status": "failed", "error": err_str}


async def _run_due_scheduled_posts(*, trigger: str = "auto_scheduler") -> dict[str, Any]:
    if _run_lock.locked():
        return {"status": "busy"}

    async with _run_lock:
        now = datetime.now(timezone.utc)
        _monitor.poll_count += 1
        _monitor.last_poll_utc = now

        # Enforce active IST scheduler window (default 10:00 PM IST – Next Day 10:00 AM IST) on automatic polls
        if trigger == "auto_scheduler" and _auto_cycle.respect_ist_window and not _is_within_active_ist_window(now):
            resume_utc = _get_next_ist_window_start(now)
            cd_text, _ = _fmt_countdown(resume_utc, now)
            sh, sm, _eh, _em = _get_window_bounds()
            start_lbl = _fmt_hhmm_12h(sh, sm)
            _monitor.last_poll_note = (
                f"Scheduler paused outside active window ({_get_window_display_label()}) • "
                f"Resumes at {start_lbl} ({cd_text})"
            )
            return {
                "status": "outside_window",
                "window_label": _get_window_display_label(),
                "resumes_at_ist": _fmt_ist(resume_utc),
                "countdown": cd_text,
            }

        db = SessionLocal()
        try:
            scheduled_posts = (
                db.query(Post)
                .filter(Post.status == "scheduled", Post.scheduled_at.isnot(None))
                .order_by(Post.scheduled_at.asc())
                .all()
            )
            if not scheduled_posts:
                _monitor.last_poll_note = "Scheduler active — no scheduled posts queued."
                if trigger == "manual_check_due":
                    _monitor.log("Check complete: no scheduled posts are queued.")
                return {"status": "idle", "checked": 0}

            due_post: Post | None = None
            for post in scheduled_posts:
                sched_dt = post.scheduled_at
                if sched_dt is None:
                    continue
                if sched_dt.tzinfo is None:
                    sched_dt = sched_dt.replace(tzinfo=timezone.utc)
                if sched_dt <= now:
                    due_post = post
                    break

            if due_post is None:
                nxt = scheduled_posts[0]
                nxt_gen = db.get(Generation, nxt.generation_id)
                nxt_deity = db.get(Deity, nxt_gen.deity_id) if nxt_gen else None
                cd_text, _ = _fmt_countdown(nxt.scheduled_at, now)
                _monitor.last_poll_note = (
                    f"Scheduler active ({len(scheduled_posts)} queued) • Next: "
                    f"{nxt_deity.name if nxt_deity else 'Post'} at {_fmt_ist_short(nxt.scheduled_at)} ({cd_text})"
                )
                if trigger == "manual_check_due":
                    _monitor.log(
                        f"Check complete: 0 posts due right now — next scheduled post is "
                        f"{nxt_deity.name if nxt_deity else 'Post'} at {_fmt_ist_short(nxt.scheduled_at)} ({cd_text}). "
                        f"Use 'Start Schedule Run Now' to publish immediately."
                    )
                return {"status": "waiting", "next_post_id": nxt.id, "countdown": cd_text}

            _monitor.last_poll_note = f"Due post #{due_post.id} picked up by {trigger}!"
            return await _execute_scheduled_post(db, due_post, trigger=trigger, bypass_spacing=False)
        finally:
            db.close()


async def _run_next_scheduled_now(post_id: int | None = None) -> dict[str, Any]:
    if _run_lock.locked():
        return {"status": "busy", "detail": "A schedule run is already executing."}

    async with _run_lock:
        now = datetime.now(timezone.utc)
        _monitor.last_poll_utc = now
        db = SessionLocal()
        try:
            if post_id is not None:
                target = db.get(Post, post_id)
                if not target or target.status not in ("scheduled", "failed"):
                    _monitor.run_status = "failed"
                    _monitor.run_error = f"Post #{post_id} not found or already published."
                    _monitor.log(_monitor.run_error)
                    return {"status": "failed", "error": _monitor.run_error}
                if target.status == "failed":
                    target.status = "scheduled"
                    target.error = ""
                    db.commit()
            else:
                target = (
                    db.query(Post)
                    .filter(Post.status == "scheduled", Post.scheduled_at.isnot(None))
                    .order_by(Post.scheduled_at.asc())
                    .first()
                )
                if not target:
                    _monitor.last_poll_note = "No scheduled posts available to run."
                    _monitor.log("Manual schedule run clicked, but no scheduled posts are queued.")
                    return {"status": "idle", "detail": "No scheduled posts queued."}

            _monitor.last_poll_note = f"Executing scheduled post #{target.id} immediately (manual Start Schedule Run)..."
            return await _execute_scheduled_post(
                db,
                target,
                trigger="manual_run_now",
                bypass_spacing=True,
            )
        finally:
            db.close()


def trigger_manual_schedule_run(
    *,
    mode: str = "run_next",  # run_next | check_due
    post_id: int | None = None,
) -> dict[str, Any]:
    global _manual_task
    if _run_lock.locked() or (_manual_task and not _manual_task.done()):
        return get_scheduler_live_state()

    if mode == "check_due":
        _monitor.log("Manual 'Check Due Now' triggered by user...")
        _manual_task = asyncio.create_task(_run_due_scheduled_posts(trigger="manual_check_due"))
    else:
        _monitor.run_status = "running"
        _monitor.run_trigger = "manual_run_now"
        _monitor.run_error = ""
        _monitor.steps = _fresh_steps()
        _monitor.set_step("select_post", "active", "Starting background schedule run...")
        _manual_task = asyncio.create_task(_run_next_scheduled_now(post_id=post_id))
    return get_scheduler_live_state()


def get_scheduler_live_state() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    next_poll_ist = ""
    if scheduler.running:
        job = scheduler.get_job("devotional_due_posts")
        if job and job.next_run_time:
            next_poll_ist = _fmt_ist_short(job.next_run_time)

    db = SessionLocal()
    next_due_post: dict[str, Any] | None = None
    scheduled_count = 0
    posted_today_count = 0
    latest_completed = _monitor.completed_post

    try:
        sched_rows = (
            db.query(Post)
            .filter(Post.status == "scheduled", Post.scheduled_at.isnot(None))
            .order_by(Post.scheduled_at.asc())
            .all()
        )
        scheduled_count = len(sched_rows)
        if sched_rows:
            first = sched_rows[0]
            gen = db.get(Generation, first.generation_id)
            deity = db.get(Deity, gen.deity_id) if gen else None
            page = db.get(FbPage, first.fb_page_id)
            cd_text, is_due = _fmt_countdown(first.scheduled_at, now)
            img_name = Path(gen.image_path).name if (gen and gen.image_path) else ""
            next_due_post = {
                "post_id": first.id,
                "generation_id": first.generation_id,
                "deity_name": deity.name if deity else (gen.deity_id if gen else "Hindu Deity"),
                "page_name": page.page_name if page else "Facebook Page",
                "scheduled_at_ist": _fmt_ist(first.scheduled_at),
                "countdown_text": cd_text,
                "is_due_now": is_due,
                "image_url": f"/media/generated/{img_name}" if img_name else "",
            }

        today_ist_start = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).replace(tzinfo=None)
        posted_today_count = (
            db.query(Post)
            .filter(Post.status == "posted", Post.posted_at >= today_ist_start)
            .count()
        )

        # Hydrate latest completed Facebook post from DB if memory is empty after server restart
        if latest_completed is None:
            last_posted = (
                db.query(Post)
                .filter(Post.status == "posted")
                .order_by(Post.posted_at.desc(), Post.id.desc())
                .first()
            )
            if last_posted:
                lg = db.get(Generation, last_posted.generation_id)
                lp = db.get(FbPage, last_posted.fb_page_id)
                latest_completed = _serialize_completed_post(db, last_posted, lg, lp)
    finally:
        db.close()

    return {
        "scheduler_running": bool(scheduler.running),
        "poll_interval_seconds": POLL_INTERVAL_SECONDS,
        "poll_count": _monitor.poll_count,
        "last_poll_ist": _fmt_ist_short(_monitor.last_poll_utc) if _monitor.last_poll_utc else "Starting...",
        "next_poll_ist": next_poll_ist,
        "last_poll_note": _monitor.last_poll_note,
        "current_ist_time": _fmt_ist(now),
        "scheduled_count": scheduled_count,
        "posted_today_count": posted_today_count,
        "next_due_post": next_due_post,
        "active_run": {
            "status": _monitor.run_status,
            "trigger": _monitor.run_trigger,
            "post_id": _monitor.run_post_id,
            "deity_name": _monitor.run_deity_name,
            "page_name": _monitor.run_page_name,
            "image_url": _monitor.run_image_url,
            "started_at_ist": _monitor.run_started_ist,
            "finished_at_ist": _monitor.run_finished_ist,
            "error": _monitor.run_error,
            "steps": _monitor.steps,
        },
        "completed_post": latest_completed,
        "recent_runs": _monitor.recent_runs,
        "logs": _monitor.logs[-25:],
        "active_window": {
            "enabled": _auto_cycle.respect_ist_window,
            "start_ist": _get_effective_window(now)["start_ist"],
            "end_ist": _get_effective_window(now)["end_ist"],
            "normal_start_ist": _auto_cycle.window_start_ist,
            "normal_end_ist": _auto_cycle.window_end_ist,
            "override_date_ist": _auto_cycle.override_date_ist,
            "override_active": _get_effective_window(now)["is_override_active"],
            "label": _get_window_display_label(now),
            "is_active_now": _is_within_active_ist_window(now),
            "next_start_ist": _fmt_ist(_get_next_ist_window_start(now)),
        },
        "auto_cycle": _auto_cycle.to_dict(),
        "prefetch": _get_prefetch_summary(),
    }


def _get_prefetch_summary() -> dict[str, Any]:
    from app.services.free_sources_downloader import get_download_job_status

    dl = get_download_job_status()
    return {
        "status": dl.get("status", "idle"),
        "saved": dl.get("saved", 0),
        "skipped_duplicate": dl.get("skipped_duplicate", 0),
        "current_deity": dl.get("current_deity", ""),
        "current_source": dl.get("current_source", ""),
        "progress_percent": dl.get("progress_percent", 0),
    }


def _count_posted_today_ist(db) -> int:
    now_ist = datetime.now(IST)
    sh, sm, eh, em = _get_window_bounds()
    start_m = sh * 60 + sm
    end_m = eh * 60 + em
    now_m = now_ist.hour * 60 + now_ist.minute

    if start_m > end_m:
        # Overnight window (e.g., 10:00 PM IST -> Next Day 10:00 AM IST): count posts since this cycle's 10:00 PM start
        if now_m >= start_m:
            session_start_ist = now_ist.replace(hour=sh, minute=sm, second=0, microsecond=0)
        elif now_m < end_m:
            session_start_ist = (now_ist - timedelta(days=1)).replace(hour=sh, minute=sm, second=0, microsecond=0)
        else:
            session_start_ist = now_ist.replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        # Same-day active window (e.g., today-only 1:10 PM – 8:00 PM IST): count posts since THIS window's start!
        session_start_ist = now_ist.replace(hour=sh, minute=sm, second=0, microsecond=0)

    session_start_utc = session_start_ist.astimezone(timezone.utc).replace(tzinfo=None)
    return (
        db.query(Post)
        .filter(Post.status == "posted", Post.posted_at >= session_start_utc)
        .count()
    )


def _is_within_active_ist_window(now_utc: datetime) -> bool:
    sh, sm, eh, em = _get_window_bounds()
    return is_within_ist_window(now_utc, start_hour=sh, start_minute=sm, end_hour=eh, end_minute=em)


def _is_within_ist_daytime(now_utc: datetime) -> bool:
    """Backwards-compatible alias for active IST scheduler window check."""
    return _is_within_active_ist_window(now_utc)


async def _sleep_interruptible(total_seconds: int, is_pacing_delay: bool = False) -> bool:
    """Sleeps while checking if stopped or awakened early; returns False immediately if user stops Auto-Cycle."""
    _auto_cycle_wake_event.clear()
    deadline = datetime.now(timezone.utc) + timedelta(seconds=max(1, total_seconds))
    if is_pacing_delay:
        _auto_cycle.next_post_at_utc = deadline
    else:
        _auto_cycle.next_post_at_utc = None
    try:
        while _auto_cycle.enabled:
            now_chk = datetime.now(timezone.utc)
            rem = (deadline - now_chk).total_seconds()
            if rem <= 0:
                _auto_cycle.next_post_at_utc = None
                return True
            # Wake immediately if the active IST window just ended during a pacing sleep (e.g. right at 10:00 AM IST)
            if (
                is_pacing_delay
                and _auto_cycle.respect_ist_window
                and _saw_active_window_this_run
                and not _is_within_active_ist_window(now_chk)
            ):
                _auto_cycle.next_post_at_utc = None
                return True
            try:
                await asyncio.wait_for(_auto_cycle_wake_event.wait(), timeout=min(2.0, rem))
                # Awakened early via settings update, override or stop!
                _auto_cycle_wake_event.clear()
                _auto_cycle.next_post_at_utc = None
                return True
            except asyncio.TimeoutError:
                pass
        _auto_cycle.next_post_at_utc = None
        return False
    finally:
        if not is_pacing_delay:
            _auto_cycle.next_post_at_utc = None


async def _auto_cycle_worker() -> None:
    """
    Continuous AutomatePinterest-style 10-Post Facebook Policy Drip Loop:
      1. Publishes scheduled Hindu God posts 1-by-1 (starting from the earliest queued post)
      2. Pauses with Facebook-safe anti-spam pacing delay (+ organic jitter) between posts
      3. Respects configured IST active window (default 10:00 PM IST – Next Day 10:00 AM IST) when enabled
      4. After 10 posts complete (or queue empties), AUTOMATICALLY regenerates 10 fresh
         unique deduplicated Hindu Gods, approves/schedules them, and starts the next cycle!
    """
    _monitor.log(
        f"Auto-Cycle #{_auto_cycle.cycle_number} started "
        f"({_auto_cycle.batch_size} posts/cycle, {_auto_cycle.pacing_minutes}m FB policy delay, "
        f"window={_get_window_display_label()}, auto_regenerate={_auto_cycle.auto_regenerate})."
    )
    try:
        while _auto_cycle.enabled:
            now_utc = datetime.now(timezone.utc)
            eff_win = _get_effective_window(now_utc)
            global _saw_active_window_this_run

            # Automatically revert expired one-day schedule override back to the permanent normal schedule
            if eff_win["override_expired"] and _auto_cycle.override_date_ist:
                old_ov = f"{_auto_cycle.override_date_ist} {_auto_cycle.override_start_ist}–{_auto_cycle.override_end_ist} IST"
                _auto_cycle.override_date_ist = ""
                _auto_cycle.override_start_ist = ""
                _auto_cycle.override_end_ist = ""
                # Do NOT auto-terminate when transitioning from a today-only override back to tonight's normal window
                _saw_active_window_this_run = False
                _save_auto_cycle_state()
                _monitor.log(
                    f"Temporary override ({old_ov}) finished — automatically reverted to normal schedule "
                    f"({_get_window_display_label(now_utc)})."
                )
                eff_win = _get_effective_window(now_utc)

            start_lbl = eff_win["start_label"]
            win_lbl = eff_win["label"]

            # 1. Respect configured IST active window (today-only override or normal 10:00 PM – 10:00 AM IST)
            active_window_now = eff_win["is_active_now"]
            if active_window_now:
                _saw_active_window_this_run = True

            if _auto_cycle.respect_ist_window and not active_window_now:
                _auto_cycle.status = "paused_night"
                try:
                    from app.services.free_sources_downloader import get_download_job_status

                    dl_running = get_download_job_status().get("status") == "running"
                except Exception:
                    dl_running = False

                if should_trigger_window_end_shutdown(
                    auto_shutdown_enabled=_auto_cycle.auto_shutdown_at_window_end,
                    respect_ist_window=_auto_cycle.respect_ist_window,
                    saw_active_window=_saw_active_window_this_run,
                    is_active_now=active_window_now,
                    has_inflight_post=_run_lock.locked(),
                    has_inflight_download=dl_running,
                ):
                    _auto_cycle.note = (
                        f"Active window ({win_lbl}) completed and all in-flight jobs finished — "
                        f"auto-terminating Devotional Post Studio cleanly..."
                    )
                    _trigger_graceful_server_shutdown(
                        f"Auto-Terminate at Window End triggered ({win_lbl} finished cleanly) — shutting down server."
                    )
                    break

                if _auto_cycle.auto_shutdown_at_window_end and _saw_active_window_this_run and dl_running:
                    _auto_cycle.note = (
                        f"Active window ({win_lbl}) ended — waiting for background image download "
                        f"to finish before auto-terminating cleanly..."
                    )
                    if not await _sleep_interruptible(10, is_pacing_delay=False):
                        break
                    continue

                _auto_cycle.note = (
                    f"Paused outside active scheduler window ({win_lbl}) — "
                    f"resumes automatically at {start_lbl}."
                )
                if not await _sleep_interruptible(60, is_pacing_delay=False):
                    break
                continue

            # 1b. Enforce Facebook-safe Daily Posting Cap (default 10 posts/cycle; 0 = unlimited)
            if _auto_cycle.daily_post_cap > 0:
                db = SessionLocal()
                try:
                    posted_today = _count_posted_today_ist(db)
                finally:
                    db.close()
                if posted_today >= _auto_cycle.daily_post_cap:
                    _auto_cycle.status = "paused_daily_cap"
                    _auto_cycle.note = (
                        f"Daily Facebook safety cap reached ({posted_today}/{_auto_cycle.daily_post_cap} posted in this window) — "
                        f"automatically resumes at {start_lbl}! (Pre-fetching fresh images silently in background.)"
                    )
                    # Quietly pre-fetch fresh unique images from the 3 URLs while waiting for tomorrow
                    await _run_background_prefetch()
                    if not await _sleep_interruptible(60, is_pacing_delay=False):
                        break
                    continue

            # 2. Pick next scheduled post with strict deity diversity cooldown (never repeat same God back-to-back!)
            db = SessionLocal()
            try:
                all_scheduled = (
                    db.query(Post)
                    .filter(Post.status == "scheduled", Post.scheduled_at.isnot(None))
                    .order_by(Post.scheduled_at.asc(), Post.id.asc())
                    .all()
                )
                scheduled_count = len(all_scheduled)
                recent_posted_deities = [
                    r[0]
                    for r in db.query(Generation.deity_id)
                    .join(Post, Post.generation_id == Generation.id)
                    .filter(Post.status == "posted")
                    .order_by(Post.posted_at.desc(), Post.id.desc())
                    .limit(6)
                    .all()
                ]
                recent_deity_set = set(recent_posted_deities)
                last_posted_deity = recent_posted_deities[0] if recent_posted_deities else ""

                next_post = None
                for cand_post in all_scheduled:
                    cg = db.get(Generation, cand_post.generation_id)
                    if cg and cg.deity_id not in recent_deity_set:
                        next_post = cand_post
                        break
                if next_post is None and all_scheduled:
                    for cand_post in all_scheduled:
                        cg = db.get(Generation, cand_post.generation_id)
                        if cg and cg.deity_id != last_posted_deity:
                            next_post = cand_post
                            break
                if next_post is None and all_scheduled:
                    next_post = all_scheduled[0]
            finally:
                db.close()

            # Only trigger background pre-fetch when we are NOT about to run inline regeneration right below
            will_regen_now = (next_post is None) or (
                _auto_cycle.posted_in_cycle >= _auto_cycle.batch_size and scheduled_count < _auto_cycle.batch_size
            )
            if not will_regen_now:
                await _run_background_prefetch()

            # If cycle finished 10 posts AND we already have >= batch_size diverse posts queued, advance cycle cleanly
            # without piling duplicate/extra batches ahead of the existing queue!
            if _auto_cycle.posted_in_cycle >= _auto_cycle.batch_size and scheduled_count >= _auto_cycle.batch_size:
                _auto_cycle.cycle_number += 1
                _auto_cycle.posted_in_cycle = 0
                _save_auto_cycle_state()
                _monitor.log(
                    f"Cycle #{_auto_cycle.cycle_number - 1} complete — advancing to Cycle #{_auto_cycle.cycle_number} "
                    f"using {scheduled_count} verified unique scheduled posts already queued."
                )

            needs_regen = (next_post is None) or (
                _auto_cycle.posted_in_cycle >= _auto_cycle.batch_size and scheduled_count < _auto_cycle.batch_size
            )
            if needs_regen:
                if not _auto_cycle.auto_regenerate:
                    _auto_cycle.enabled = False
                    _auto_cycle.status = "stopped"
                    _auto_cycle.note = f"Completed {_auto_cycle.posted_in_cycle}/{_auto_cycle.batch_size} posts (Auto-Regenerate OFF)."
                    _save_auto_cycle_state()
                    _monitor.log(_auto_cycle.note)
                    break

                _auto_cycle.status = "regenerating"
                _auto_cycle.note = (
                    f"Cycle #{_auto_cycle.cycle_number} complete ({_auto_cycle.posted_in_cycle}/{_auto_cycle.batch_size}) — "
                    f"auto-regenerating {_auto_cycle.batch_size} fresh unique Hindu Gods..."
                )
                _monitor.log(_auto_cycle.note)

                db = SessionLocal()
                try:
                    unused_deities = count_deities_with_unused_references(db)
                finally:
                    db.close()

                # Automatically download fresh unique Hindu God images across free sources
                # whenever unused deities drop below 14 or batch_size!
                if unused_deities < max(14, _auto_cycle.batch_size):
                    _auto_cycle.note = (
                        f"Only {unused_deities} deities have never-posted images — running Playwright search on "
                        f"Google Images ('Hindu Deities') & Bing Images ('Hindu Deities 4K')..."
                    )
                    _monitor.log(_auto_cycle.note)
                    try:
                        from app.config import settings as _cfg
                        from app.services.free_sources_downloader import (
                            DEFAULT_BING_QUERY,
                            DEFAULT_GOOGLE_QUERY,
                            DEFAULT_SOURCES,
                            find_deities_needing_fresh_images,
                            run_free_sources_download_job,
                        )

                        dl_max = 4 if _cfg.low_memory_mode else 14
                        dl_per = 1 if _cfg.low_memory_mode else 2
                        dl_sources = (
                            ["bing_images"]
                            if _cfg.low_memory_mode
                            else list(DEFAULT_SOURCES)
                        )
                        needing = find_deities_needing_fresh_images(max_deities=dl_max)
                        await run_free_sources_download_job(
                            sources=dl_sources,
                            use_live_browser=not _cfg.low_memory_mode,
                            show_browser=False,
                            target_format=_auto_cycle.size,
                            images_per_deity=dl_per,
                            only_missing=False,
                            deity_ids=needing or None,
                            google_query=DEFAULT_GOOGLE_QUERY,
                            bing_query=DEFAULT_BING_QUERY,
                        )
                    except Exception as dl_err:
                        _monitor.log(f"Auto-download replenish note: {dl_err}")

                db = SessionLocal()
                try:
                    batch = await generate_unique_lord_batch(
                        db,
                        count=_auto_cycle.batch_size,
                        language=_auto_cycle.language,
                        size=_auto_cycle.size,
                        source_mode="best_quality",
                        add_frame=False,
                        use_fast_offline=False,
                    )
                    gen_ids = [g.id for g in batch["items"]]
                    if not gen_ids:
                        _auto_cycle.note = (
                            "No unused unique images available yet — cooling down 3 min before next 3-URL deep-page fetch..."
                        )
                        _monitor.log(_auto_cycle.note)
                        if not await _sleep_interruptible(180, is_pacing_delay=False):
                            break
                        continue

                    # Always resolve a valid existing Facebook Page (in case user replaced the default page!)
                    target_page = db.get(FbPage, _auto_cycle.page_id)
                    if target_page is None:
                        target_page = (
                            db.query(FbPage)
                            .order_by(FbPage.is_default.desc(), FbPage.id.desc())
                            .first()
                        )
                        if target_page is not None:
                            _auto_cycle.page_id = target_page.id
                            _save_auto_cycle_state()
                    approve_and_schedule_generations(
                        db,
                        generation_ids=gen_ids,
                        page_id=_auto_cycle.page_id,
                    )
                    if _auto_cycle.posted_in_cycle >= _auto_cycle.batch_size:
                        _auto_cycle.cycle_number += 1
                        _auto_cycle.posted_in_cycle = 0
                    _save_auto_cycle_state()
                    _monitor.log(
                        f"Auto-regenerated & scheduled {len(gen_ids)} brand-new unique Hindu Gods — "
                        f"continuing Cycle #{_auto_cycle.cycle_number}!"
                    )
                except Exception as regen_err:
                    _monitor.log(f"Auto-regenerate warning: {regen_err} — retrying in 2 min...")
                    if not await _sleep_interruptible(120, is_pacing_delay=False):
                        break
                    continue
                finally:
                    db.close()
                    try:
                        from app.services.memory_guard import reclaim_memory

                        reclaim_memory("auto_cycle_regen_complete", release_ocr=True)
                    except Exception:
                        pass

                # Small breather after regeneration before picking the first post of the new cycle
                if not await _sleep_interruptible(5, is_pacing_delay=False):
                    break
                continue

            # 3. Re-check active IST window right before launching Edge (in case prefetch/regen crossed 10:00 AM IST!)
            if _auto_cycle.respect_ist_window and not _is_within_active_ist_window(datetime.now(timezone.utc)):
                continue

            # Publish the next scheduled post cleanly under _run_lock
            _auto_cycle.status = "posting"
            _auto_cycle.next_post_at_utc = None
            _auto_cycle.note = (
                f"Cycle #{_auto_cycle.cycle_number} ({_auto_cycle.posted_in_cycle + 1}/{_auto_cycle.batch_size}) • "
                f"Publishing scheduled post #{next_post.id}..."
            )
            async with _run_lock:
                db = SessionLocal()
                try:
                    fresh_post = db.get(Post, next_post.id)
                    if fresh_post and fresh_post.status == "scheduled":
                        res = await _execute_scheduled_post(
                            db,
                            fresh_post,
                            trigger=f"auto_cycle_{_auto_cycle.cycle_number}",
                            bypass_spacing=True,
                        )
                    else:
                        res = {"status": "skipped"}
                finally:
                    db.close()
                    try:
                        from app.services.memory_guard import reclaim_memory

                        reclaim_memory("auto_cycle_post_complete", release_ocr=True)
                    except Exception:
                        pass

            if not _auto_cycle.enabled:
                break

            if res.get("status") == "completed":
                _auto_cycle.posted_in_cycle += 1
                _auto_cycle.total_posted_auto += 1
                _save_auto_cycle_state()
                # Organic FB policy-compliant drip pacing delay (+ light natural jitter)
                jitter_sec = random.randint(10, 30) if _auto_cycle.pacing_minutes <= 5 else random.randint(15, 75)
                delay_sec = max(60, _auto_cycle.pacing_minutes * 60 + jitter_sec)
                _auto_cycle.status = "waiting_delay"
                _auto_cycle.note = (
                    f"Cycle #{_auto_cycle.cycle_number} ({_auto_cycle.posted_in_cycle}/{_auto_cycle.batch_size} posted) • "
                    f"FB Anti-Spam Pacing: waiting {_auto_cycle.pacing_minutes}m before next Lord post..."
                )
                _monitor.log(
                    f"[FB Anti-Spam Pacing] {_auto_cycle.posted_in_cycle}/{_auto_cycle.batch_size} done in Cycle #{_auto_cycle.cycle_number}. "
                    f"Waiting ~{_auto_cycle.pacing_minutes} min before next scheduled post..."
                )
                if not await _sleep_interruptible(delay_sec, is_pacing_delay=True):
                    break
            elif res.get("status") in ("duplicate_skipped", "watermark_skipped"):
                reason_lbl = "watermarked/text" if res.get("status") == "watermark_skipped" else "duplicate"
                _monitor.log(f"Skipped {reason_lbl} scheduled post #{next_post.id} — advancing immediately to next clean Hindu God.")
                if not await _sleep_interruptible(3, is_pacing_delay=False):
                    break
            elif res.get("status") == "transient_retry":
                err_low = str(res.get("error") or "").lower()
                is_offline = (
                    "err_internet_disconnected" in err_low
                    or "currently offline" in err_low
                    or "facebook offline" in err_low
                )
                wait_s = 240 if is_offline else 180
                _auto_cycle.status = "waiting_delay"
                _auto_cycle.note = (
                    f"Cycle #{_auto_cycle.cycle_number} • Transient {'network' if is_offline else 'Facebook'} error on #{next_post.id} "
                    f"(Retry {res.get('retry_count', 1)}/3 queued) — waiting {wait_s // 60}m before retrying..."
                )
                _monitor.log(_auto_cycle.note)
                if not await _sleep_interruptible(wait_s, is_pacing_delay=True):
                    break
            elif res.get("status") == "failed":
                # Cooldown 3 minutes after a transient Facebook glitch before advancing
                _auto_cycle.status = "waiting_delay"
                _auto_cycle.note = (
                    f"Cycle #{_auto_cycle.cycle_number} • Transient Facebook error on #{next_post.id} — "
                    f"cooling down 3m before continuing to next scheduled post..."
                )
                _monitor.log(_auto_cycle.note)
                if not await _sleep_interruptible(180, is_pacing_delay=True):
                    break
            else:
                if not await _sleep_interruptible(5, is_pacing_delay=False):
                    break
    finally:
        _auto_cycle.next_post_at_utc = None
        if not _auto_cycle.enabled:
            _auto_cycle.status = "stopped"
            _auto_cycle.note = (
                f"Auto-Cycle paused by user ({_auto_cycle.posted_in_cycle}/{_auto_cycle.batch_size} in Cycle #{_auto_cycle.cycle_number}, "
                f"{_auto_cycle.total_posted_auto} total auto-posted)."
            )


def start_auto_cycle(
    *,
    pacing_minutes: int = 5,
    daily_post_cap: int = 10,
    batch_size: int = 10,
    language: str = "Telugu",
    size: str = "1080x1350",
    page_id: int = 1,
    auto_regenerate: bool = True,
    respect_ist_window: bool = True,
    auto_shutdown_at_window_end: bool = True,
    window_start_ist: str | None = None,
    window_end_ist: str | None = None,
    override_date_ist: str | None = None,
    override_start_ist: str | None = None,
    override_end_ist: str | None = None,
    initial_posted_in_cycle: int | None = None,
) -> dict[str, Any]:
    global _auto_cycle_task
    if window_start_ist is not None:
        sh, sm = _parse_hhmm(window_start_ist, IST_WINDOW_START_HOUR, IST_WINDOW_START_MINUTE)
        _auto_cycle.window_start_ist = f"{sh:02d}:{sm:02d}"
    if window_end_ist is not None:
        eh, em = _parse_hhmm(window_end_ist, IST_WINDOW_END_HOUR, IST_WINDOW_END_MINUTE)
        _auto_cycle.window_end_ist = f"{eh:02d}:{em:02d}"
    if override_date_ist is not None:
        _auto_cycle.override_date_ist = override_date_ist.strip()
    if override_start_ist is not None:
        if override_start_ist.strip():
            osh, osm = _parse_hhmm(override_start_ist, IST_WINDOW_START_HOUR, IST_WINDOW_START_MINUTE)
            _auto_cycle.override_start_ist = f"{osh:02d}:{osm:02d}"
        else:
            _auto_cycle.override_start_ist = ""
    if override_end_ist is not None:
        if override_end_ist.strip():
            oeh, oem = _parse_hhmm(override_end_ist, IST_WINDOW_END_HOUR, IST_WINDOW_END_MINUTE)
            _auto_cycle.override_end_ist = f"{oeh:02d}:{oem:02d}"
        else:
            _auto_cycle.override_end_ist = ""

    if _auto_cycle.enabled and _auto_cycle_task and not _auto_cycle_task.done():
        # Update settings dynamically while active and wake sleeper
        _auto_cycle.batch_size = max(1, min(15, batch_size))
        _auto_cycle.pacing_minutes = max(5, min(120, pacing_minutes))
        _auto_cycle.daily_post_cap = max(0, min(50, daily_post_cap))
        _auto_cycle.language = language
        _auto_cycle.size = size
        _auto_cycle.page_id = page_id
        _auto_cycle.auto_regenerate = auto_regenerate
        _auto_cycle.respect_ist_window = respect_ist_window
        _auto_cycle.auto_shutdown_at_window_end = auto_shutdown_at_window_end
        _save_auto_cycle_state()
        _auto_cycle_wake_event.set()
        return get_scheduler_live_state()

    _auto_cycle.enabled = True
    _auto_cycle.status = "posting"
    _auto_cycle.batch_size = max(1, min(15, batch_size))
    if initial_posted_in_cycle is not None:
        _auto_cycle.posted_in_cycle = max(0, min(_auto_cycle.batch_size - 1, initial_posted_in_cycle))
    _auto_cycle.pacing_minutes = max(5, min(120, pacing_minutes))
    _auto_cycle.daily_post_cap = max(0, min(50, daily_post_cap))
    _auto_cycle.language = language
    _auto_cycle.size = size
    _auto_cycle.page_id = page_id
    _auto_cycle.auto_regenerate = auto_regenerate
    _auto_cycle.respect_ist_window = respect_ist_window
    _auto_cycle.auto_shutdown_at_window_end = auto_shutdown_at_window_end
    if not _auto_cycle.started_at_ist:
        _auto_cycle.started_at_ist = _fmt_ist(datetime.now(timezone.utc))
    cap_txt = f"{_auto_cycle.daily_post_cap}/day cap" if _auto_cycle.daily_post_cap > 0 else "unlimited/day"
    _auto_cycle.note = (
        f"Starting Cycle #{_auto_cycle.cycle_number} ({_auto_cycle.batch_size} posts, "
        f"{_auto_cycle.pacing_minutes}m FB policy delay, {cap_txt}, window {_get_window_display_label()})..."
    )
    _save_auto_cycle_state()

    _auto_cycle_task = asyncio.create_task(_auto_cycle_worker())
    return get_scheduler_live_state()


def update_auto_cycle_settings(
    *,
    daily_post_cap: int | None = None,
    pacing_minutes: int | None = None,
    auto_regenerate: bool | None = None,
    respect_ist_window: bool | None = None,
    auto_shutdown_at_window_end: bool | None = None,
    window_start_ist: str | None = None,
    window_end_ist: str | None = None,
    override_date_ist: str | None = None,
    override_start_ist: str | None = None,
    override_end_ist: str | None = None,
) -> dict[str, Any]:
    changed = False
    if daily_post_cap is not None:
        _auto_cycle.daily_post_cap = max(0, min(50, daily_post_cap))
        changed = True
    if pacing_minutes is not None:
        _auto_cycle.pacing_minutes = max(5, min(120, pacing_minutes))
        # If currently sleeping between posts with a longer remaining delay, clamp it to the new delay
        if _auto_cycle.status == "waiting_delay" and _auto_cycle.next_post_at_utc is not None:
            now_utc = datetime.now(timezone.utc)
            max_deadline = now_utc + timedelta(minutes=_auto_cycle.pacing_minutes)
            if _auto_cycle.next_post_at_utc > max_deadline:
                _auto_cycle.next_post_at_utc = max_deadline
            _auto_cycle.note = (
                f"Cycle #{_auto_cycle.cycle_number} ({_auto_cycle.posted_in_cycle}/{_auto_cycle.batch_size} posted) • "
                f"FB Anti-Spam Pacing: waiting {_auto_cycle.pacing_minutes}m before next Lord post..."
            )
        changed = True
    if auto_regenerate is not None:
        _auto_cycle.auto_regenerate = auto_regenerate
        changed = True
    if respect_ist_window is not None:
        _auto_cycle.respect_ist_window = respect_ist_window
        changed = True
    if auto_shutdown_at_window_end is not None:
        _auto_cycle.auto_shutdown_at_window_end = auto_shutdown_at_window_end
        changed = True
    if window_start_ist is not None:
        sh, sm = _parse_hhmm(window_start_ist, IST_WINDOW_START_HOUR, IST_WINDOW_START_MINUTE)
        _auto_cycle.window_start_ist = f"{sh:02d}:{sm:02d}"
        changed = True
    if window_end_ist is not None:
        eh, em = _parse_hhmm(window_end_ist, IST_WINDOW_END_HOUR, IST_WINDOW_END_MINUTE)
        _auto_cycle.window_end_ist = f"{eh:02d}:{em:02d}"
        changed = True
    if override_date_ist is not None:
        _auto_cycle.override_date_ist = override_date_ist.strip()
        changed = True
    if override_start_ist is not None:
        if override_start_ist.strip():
            osh, osm = _parse_hhmm(override_start_ist, IST_WINDOW_START_HOUR, IST_WINDOW_START_MINUTE)
            _auto_cycle.override_start_ist = f"{osh:02d}:{osm:02d}"
        else:
            _auto_cycle.override_start_ist = ""
        changed = True
    if override_end_ist is not None:
        if override_end_ist.strip():
            oeh, oem = _parse_hhmm(override_end_ist, IST_WINDOW_END_HOUR, IST_WINDOW_END_MINUTE)
            _auto_cycle.override_end_ist = f"{oeh:02d}:{oem:02d}"
        else:
            _auto_cycle.override_end_ist = ""
        changed = True

    if changed:
        _save_auto_cycle_state()
        _auto_cycle_wake_event.set()
        cap_str = f"{_auto_cycle.daily_post_cap}/day" if _auto_cycle.daily_post_cap > 0 else "unlimited"
        _monitor.log(
            f"Auto-Cycle settings updated live: cap={cap_str}, "
            f"pacing={_auto_cycle.pacing_minutes}m, window={_get_window_display_label()}, "
            f"window_guard={_auto_cycle.respect_ist_window}, auto_regen={_auto_cycle.auto_regenerate}"
        )
    return get_scheduler_live_state()


def sync_auto_cycle_default_page(page_id: int) -> None:
    """Updates Auto-Cycle's target Facebook Page ID whenever the user saves a new default page."""
    if page_id and _auto_cycle.page_id != page_id:
        _auto_cycle.page_id = page_id
        _save_auto_cycle_state()
        _auto_cycle_wake_event.set()
        _monitor.log(f"Auto-Cycle synced to newly connected default Facebook Page (id={page_id}).")


def stop_auto_cycle() -> dict[str, Any]:
    _auto_cycle.enabled = False
    _auto_cycle.next_post_at_utc = None
    _auto_cycle.status = "stopped"
    _auto_cycle.note = "Stop requested — Auto-Cycle paused cleanly."
    _save_auto_cycle_state()
    _auto_cycle_wake_event.set()
    _monitor.log("Auto-Cycle stopped by user.")
    return get_scheduler_live_state()


async def _run_background_prefetch() -> None:
    """
    Isolated non-blocking background pre-fetcher: whenever unused unique deities drop
    below 10, silently launches the 3-URL downloader (Pixabay Photos, Unsplash, Pixabay Images)
    without ever locking or disturbing the active Facebook posting scheduler!
    """
    try:
        from app.services.free_sources_downloader import (
            find_deities_needing_fresh_images,
            get_download_job_status,
            start_smart_prefetch_latest,
        )

        if get_download_job_status().get("status") == "running":
            return

        db = SessionLocal()
        try:
            unused = await asyncio.to_thread(count_deities_with_unused_references, db)
        finally:
            db.close()

        needing = await asyncio.to_thread(find_deities_needing_fresh_images, 14)

        if unused < 16 or len(needing) >= 4:
            _monitor.log(
                f"Background Pre-Fetch triggered ({unused} deities have unused refs, {len(needing)} major deities need fresh images) — pulling fresh unique Hindu God images without disturbing scheduler..."
            )
            start_smart_prefetch_latest(
                target_format=_auto_cycle.size or "1080x1350",
                images_per_deity=2,
                show_browser=False,
            )
    except Exception as exc:
        logger.debug("Background pre-fetch skipped: %s", exc)


async def _run_continuous_replenish() -> None:
    db = SessionLocal()
    try:
        added = await ensure_continuous_daily_queue(db)
        if added:
            _monitor.log(f"Continuous Daily Auto-Post added {added} new unique devotional post(s).")
    except Exception as exc:
        logger.error("Continuous daily replenish error: %s", exc)
    finally:
        db.close()


def start_scheduler() -> None:
    global _auto_cycle_task
    if not scheduler.running:
        scheduler.add_job(
            _run_due_scheduled_posts,
            trigger="interval",
            seconds=POLL_INTERVAL_SECONDS,
            id="devotional_due_posts",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=300,
        )
        scheduler.add_job(
            _run_background_prefetch,
            trigger="interval",
            minutes=10,
            id="devotional_background_prefetch",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=300,
        )
        scheduler.add_job(
            _run_continuous_replenish,
            trigger="interval",
            minutes=60,
            id="devotional_continuous_replenish",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=600,
        )
        scheduler.start()
        _monitor.log(
            f"Background Scheduler started (polls every {POLL_INTERVAL_SECONDS}s + 10m isolated 3-URL pre-fetch)."
        )

    # Automatically resume persisted Auto-Cycle across restarts after a brief 15s grace delay
    # so cloud health checks (/api/health) always succeed cleanly before background work begins.
    try:
        if _load_auto_cycle_state() and (_auto_cycle_task is None or _auto_cycle_task.done()):
            _monitor.log(
                f"Auto-resuming persisted Auto-Cycle #{_auto_cycle.cycle_number} in 15s "
                f"({_auto_cycle.posted_in_cycle}/{_auto_cycle.batch_size}, {_auto_cycle.pacing_minutes}m delay, "
                f"cap={_auto_cycle.daily_post_cap}/day)..."
            )

            async def _delayed_auto_cycle_resume() -> None:
                await asyncio.sleep(15)
                if _auto_cycle.enabled:
                    await _auto_cycle_worker()

            _auto_cycle_task = asyncio.create_task(_delayed_auto_cycle_resume())
    except Exception as exc:
        logger.warning("Auto-Cycle startup resume skipped: %s", exc)


def stop_scheduler() -> None:
    # Note: do NOT clear persisted SQLite 'enabled' flag on server shutdown so restarts auto-resume!
    _auto_cycle.enabled = False
    if scheduler.running:
        scheduler.shutdown(wait=False)
