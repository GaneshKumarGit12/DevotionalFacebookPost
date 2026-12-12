from __future__ import annotations

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class DeityOut(BaseModel):
    id: str
    name: str
    short_name: str
    category: str
    filter_group: str
    iconography: str
    palette: str
    mantra: str
    weekday: str
    hashtags: list[str]
    sort_order: int


class OccasionOut(BaseModel):
    id: str
    name: str
    tithi_or_date: str
    hashtags: list[str]
    greeting: str
    default_deity_id: str


class GenerateRequest(BaseModel):
    deity_id: str
    occasion_id: str | None = "tuesday_hanuman"
    style: str = "Traditional Tanjore"
    size: str = "1080x1080"
    language: str = "Telugu"
    caption_mode: Literal["template", "llm"] = "template"
    seed: int | None = None
    extra_prompt: str = ""
    add_frame: bool = False
    add_mantra_overlay: bool = False
    add_watermark: bool = False
    watermark_text: str = ""
    include_ai_disclosure: bool = False
    hashtag_count: int = Field(default=6, ge=3, le=15)


class GenerateImageRequest(BaseModel):
    deity_id: str
    style: str = "Traditional Tanjore"
    size: str = "1080x1080"
    seed: int | None = None
    extra_prompt: str = ""
    add_frame: bool = False
    add_mantra_overlay: bool = False
    add_watermark: bool = False
    watermark_text: str = ""
    generation_id: int | None = None


class GenerateCaptionRequest(BaseModel):
    deity_id: str
    occasion_id: str | None = None
    language: str = "Telugu"
    mode: Literal["template", "llm"] = "template"
    include_ai_disclosure: bool = False
    hashtag_count: int = Field(default=6, ge=3, le=15)


class GenerationOut(BaseModel):
    id: int
    deity_id: str
    deity_name: str
    occasion_id: str | None
    style: str
    size: str
    language: str
    prompt: str
    seed: int
    provider: str
    image_url: str
    caption: str
    hashtags: list[str]
    status: str
    created_at: datetime


class GenerationUpdateRequest(BaseModel):
    caption: str | None = None
    hashtags: list[str] | None = None


class FbPageCreate(BaseModel):
    page_id: str = ""
    page_name: str
    page_url: str = ""
    method: Literal["browser", "graph_api"] = "browser"
    session_dir: str = ""
    access_token: str = ""
    is_default: bool = False


class FbPageOut(BaseModel):
    id: int
    page_id: str
    page_name: str
    page_url: str
    method: str
    session_dir: str
    has_token: bool
    session_ready: bool
    is_default: bool
    created_at: datetime


class PostNowRequest(BaseModel):
    generation_id: int
    page_id: int
    caption: str | None = None
    hashtags: list[str] | None = None


class SchedulePostRequest(BaseModel):
    generation_id: int
    page_id: int
    scheduled_at: datetime
    caption: str | None = None
    hashtags: list[str] | None = None


class PostOut(BaseModel):
    id: int
    generation_id: int
    fb_page_id: int
    page_name: str
    deity_id: str
    deity_name: str
    image_url: str
    caption: str
    scheduled_at: datetime | None
    posted_at: datetime | None
    fb_post_id: str
    proof_screenshot_url: str
    verified_in_feed: bool = False
    verification_note: str = ""
    error: str
    status: str


class AutoPlanRequest(BaseModel):
    page_id: int
    days: int = Field(default=7, ge=1, le=14)
    post_hour: int = Field(default=22, ge=0, le=23)
    post_minute: int = Field(default=0, ge=0, le=59)
    language: str = "Telugu"
    style: str = "Traditional Tanjore"
    size: str = "1080x1080"


class SettingsUpdateRequest(BaseModel):
    values: dict[str, str]
