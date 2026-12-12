from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Deity(Base):
    __tablename__ = "deities"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    short_name: Mapped[str] = mapped_column(String(60), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    filter_group: Mapped[str] = mapped_column(String(40), nullable=False, default="Other")
    iconography: Mapped[str] = mapped_column(Text, nullable=False)
    palette: Mapped[str] = mapped_column(String(200), default="sky blue, gold, sacred white")
    mantra: Mapped[str] = mapped_column(String(200), default="ॐ नमः")
    weekday: Mapped[str] = mapped_column(String(80), default="Daily")
    hashtags_json: Mapped[str] = mapped_column(Text, default="[]")
    is_active: Mapped[int] = mapped_column(Integer, default=1)
    allow_auto_schedule: Mapped[int] = mapped_column(Integer, default=1)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Occasion(Base):
    __tablename__ = "occasions"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    tithi_or_date: Mapped[str] = mapped_column(String(80), default="")
    hashtags_json: Mapped[str] = mapped_column(Text, default="[]")
    greeting: Mapped[str] = mapped_column(String(200), default="Good Morning!")
    default_deity_id: Mapped[str] = mapped_column(String(80), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Generation(Base):
    __tablename__ = "generations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    deity_id: Mapped[str] = mapped_column(String(80), ForeignKey("deities.id"), nullable=False)
    occasion_id: Mapped[str | None] = mapped_column(String(80), ForeignKey("occasions.id"), nullable=True)
    style: Mapped[str] = mapped_column(String(80), default="Traditional Tanjore")
    size: Mapped[str] = mapped_column(String(30), default="1080x1080")
    language: Mapped[str] = mapped_column(String(40), default="English")
    prompt: Mapped[str] = mapped_column(Text, default="")
    seed: Mapped[int] = mapped_column(Integer, default=0)
    provider: Mapped[str] = mapped_column(String(50), default="pollinations")
    image_path: Mapped[str] = mapped_column(String(300), default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(30), default="draft")  # draft|scheduled|posted|failed
    batch_id: Mapped[str] = mapped_column(String(64), default="")
    approval_status: Mapped[str] = mapped_column(String(30), default="approved")  # pending_review|approved|rejected
    uniqueness_score: Mapped[int] = mapped_column(Integer, default=100)
    compliance_score: Mapped[int] = mapped_column(Integer, default=100)
    compliance_notes: Mapped[str] = mapped_column(Text, default="")
    slot_label: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    deity: Mapped[Deity] = relationship("Deity", lazy="joined")
    posts: Mapped[list[Post]] = relationship("Post", back_populates="generation", cascade="all, delete-orphan")


class FbPage(Base):
    __tablename__ = "fb_pages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    page_id: Mapped[str] = mapped_column(String(120), nullable=False)
    page_name: Mapped[str] = mapped_column(String(150), nullable=False)
    page_url: Mapped[str] = mapped_column(String(350), default="")
    method: Mapped[str] = mapped_column(String(30), default="browser")  # browser | graph_api
    session_dir: Mapped[str] = mapped_column(String(400), default="")
    access_token_enc: Mapped[str] = mapped_column(Text, default="")
    is_default: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Post(Base):
    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    generation_id: Mapped[int] = mapped_column(Integer, ForeignKey("generations.id", ondelete="CASCADE"))
    fb_page_id: Mapped[int] = mapped_column(Integer, ForeignKey("fb_pages.id", ondelete="CASCADE"))
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fb_post_id: Mapped[str] = mapped_column(String(150), default="")
    proof_screenshot: Mapped[str] = mapped_column(String(300), default="")
    verified_in_feed: Mapped[int] = mapped_column(Integer, default=0)
    verification_note: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="pending")  # pending|scheduled|posted|failed|cancelled

    generation: Mapped[Generation] = relationship("Generation", back_populates="posts", lazy="joined")
    fb_page: Mapped[FbPage] = relationship("FbPage", lazy="joined")


class Template(Base):
    __tablename__ = "templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category: Mapped[str] = mapped_column(String(80), default="general")
    language: Mapped[str] = mapped_column(String(40), default="English")
    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # greeting|body|cta|blessing
    text: Mapped[str] = mapped_column(Text, nullable=False)


class ContentLedger(Base):
    """Persistent 4-layer deduplication ledger tracking every validated & posted Lord artwork."""

    __tablename__ = "content_ledger"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    generation_id: Mapped[int] = mapped_column(Integer, ForeignKey("generations.id", ondelete="CASCADE"), unique=True)
    deity_id: Mapped[str] = mapped_column(String(80), nullable=False)
    image_sha256: Mapped[str] = mapped_column(String(64), default="")
    image_dhash: Mapped[str] = mapped_column(String(32), default="")
    image_ahash: Mapped[str] = mapped_column(String(32), default="")
    source_ref_sha256: Mapped[str] = mapped_column(String(64), default="")
    source_ref_path: Mapped[str] = mapped_column(String(300), default="")
    caption_hash: Mapped[str] = mapped_column(String(64), default="")
    caption_text: Mapped[str] = mapped_column(Text, default="")
    hashtags_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(30), default="queued")  # queued|approved|posted|rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DownloadedAsset(Base):
    """Tracks every free-source URL & raw/refined image fingerprint ever seen across the 3 URLs."""

    __tablename__ = "downloaded_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(String(40), default="")
    image_url: Mapped[str] = mapped_column(String(600), default="")
    page_url: Mapped[str] = mapped_column(String(600), default="")
    deity_id: Mapped[str] = mapped_column(String(80), default="")
    rel_path: Mapped[str] = mapped_column(String(300), default="")
    raw_sha256: Mapped[str] = mapped_column(String(64), default="")
    refined_sha256: Mapped[str] = mapped_column(String(64), default="")
    dhash: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(30), default="saved")  # saved|skipped_duplicate
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PostedImageHistory(Base):
    """Permanent immutable ledger of every image ever posted to Facebook to guarantee zero re-posting."""

    __tablename__ = "posted_images"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    post_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    generation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deity_id: Mapped[str] = mapped_column(String(80), default="")
    image_path: Mapped[str] = mapped_column(String(300), default="")
    image_sha256: Mapped[str] = mapped_column(String(64), default="")
    image_dhash: Mapped[str] = mapped_column(String(32), default="")
    image_ahash: Mapped[str] = mapped_column(String(32), default="")
    source_ref_sha256: Mapped[str] = mapped_column(String(64), default="")
    source_ref_path: Mapped[str] = mapped_column(String(300), default="")
    fb_post_id: Mapped[str] = mapped_column(String(150), default="")
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


Index("idx_gen_deity", Generation.deity_id)
Index("idx_gen_batch", Generation.batch_id)
Index("idx_posts_sched", Post.scheduled_at, Post.status)
Index("idx_ledger_sha", ContentLedger.image_sha256)
Index("idx_ledger_src_sha", ContentLedger.source_ref_sha256)
Index("idx_ledger_deity", ContentLedger.deity_id)
Index("idx_dl_asset_url", DownloadedAsset.image_url)
Index("idx_dl_asset_raw_sha", DownloadedAsset.raw_sha256)
Index("idx_posted_img_sha", PostedImageHistory.image_sha256)
Index("idx_posted_img_src_sha", PostedImageHistory.source_ref_sha256)
Index("idx_posted_img_src_path", PostedImageHistory.source_ref_path)
Index("idx_posted_img_gen", PostedImageHistory.generation_id)
Index("idx_posted_img_deity", PostedImageHistory.deity_id)
