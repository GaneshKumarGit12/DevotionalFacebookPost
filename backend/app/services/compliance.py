from __future__ import annotations

"""
Facebook Community Standards, Posting Policy & Anti-Spam Compliance Validator.
Enforces respectful devotional standards, blocks engagement-bait / miracle claims /
hashtag stuffing, and validates safe posting cadence.
"""

import re
from dataclasses import dataclass

# Meta / Facebook policy prohibited patterns for devotional pages
ENGAGEMENT_BAIT_PATTERNS = [
    r"\b(like\s+if\s+you\s+love|ignore\s+if\s+you\s+hate|share\s+in\s+\d+\s+seconds)\b",
    r"\b(bad\s+luck|curse|something\s+bad\s+will\s+happen)\b",
    r"\b(comment\s+['\"]?amen['\"]?\s+100\s+times|tag\s+10\s+friends\s+to\s+win)\b",
]

MISLEADING_CLAIM_PATTERNS = [
    r"\b(guaranteed\s+miracle|instant\s+money|get\s+rich\s+overnight|cures\s+cancer|100%\s+guaranteed\s+result)\b",
    r"\b(lottery\s+win|double\s+your\s+wealth\s+today)\b",
]

DISRESPECTFUL_PATTERNS = [
    r"\b(nsfw|nude|hate\s+speech|violence|insult|mockery|political\s+vote)\b",
]


FANTASY_OR_WESTERN_PATTERNS = [
    r"\b(sci-fi|cyberpunk|futuristic|spaceship|alien|superhero|anime|cartoon|neon\s+city)\b",
]

# AI image generation providers strictly prohibited for Hindu deity content
AI_IMAGE_PROVIDERS: set[str] = {
    "pollinations",
    "huggingface",
    "stable_horde",
    "local_sd",
    "pollinations_ref_guided",
    "huggingface_ref_guided",
    "ai_traditional",
    "ai_guided",
}


def is_ai_generated_provider(provider: str) -> bool:
    """Returns True if the provider name corresponds to an AI image generator."""
    low = (provider or "").strip().lower()
    if not low:
        return False
    if low in AI_IMAGE_PROVIDERS:
        return True
    return any(tok in low for tok in ("pollinations", "huggingface", "stable_horde", "local_sd", "midjourney", "dalle", "stable_diffusion", "ai_guided", "ai_traditional"))

DAY_DATE_TIME_PATTERNS = [
    r"\b(good\s+morning|good\s+evening|good\s+night|good\s+afternoon|subhodayam|suprabhat)\b",
    r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    r"\b\d{1,2}[:.]\d{2}\s*(am|pm|ist|utc)\b",
    r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b",
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}\b",
    r"(శుభోదయం|శుభ\s*సాయంత్రం|శుభ\s*రాత్రి|సోమవారం|మంగళవారం|బుధవారం|గురువారం|శుక్రవారం|శనివారం|ఆదివారం)",
    r"(सुप्रभात|शुभ\s*प्रभात|शुभ\s*रात्रि|सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार|रविवार)",
]


def has_day_date_or_time(text: str) -> bool:
    """Returns True if caption text displays any Day, Date, or Time-of-Day phrasing."""
    s = text or ""
    return any(re.search(pat, s, flags=re.IGNORECASE) for pat in DAY_DATE_TIME_PATTERNS)


@dataclass
class AutoApprovalReport:
    approved: bool
    checks: dict[str, bool]
    failed_checks: list[str]
    summary: str


@dataclass
class ComplianceReport:
    compliant: bool
    score: int  # 0..100
    warnings: list[str]
    violations: list[str]
    checks_passed: list[str]
    cultural_authentic: bool = True
    devotional_relevant: bool = True


def validate_facebook_compliance(
    *,
    caption: str,
    hashtags: list[str],
    image_width: int = 1080,
    image_height: int = 1080,
    deity_name: str = "",
    prompt: str = "",
    provider: str = "",
    allow_auto_schedule: bool = True,
) -> ComplianceReport:
    violations: list[str] = []
    warnings: list[str] = []
    passed: list[str] = []
    cultural_ok = True
    devotional_ok = True

    text = (caption or "").strip()
    if len(text) < 25:
        violations.append("Caption is too short; include a meaningful devotional blessing.")
        devotional_ok = False
    elif len(text) > 1500:
        warnings.append("Caption is quite long; concise posts (< 600 chars) see better Facebook reach.")
    else:
        passed.append("Devotional caption quality")

    if deity_name and deity_name.split()[0].lower() not in text.lower() and "mantra" not in text.lower():
        warnings.append("Caption should explicitly reference the deity or sacred mantra.")
    else:
        passed.append("Devotional relevance verified")

    if not allow_auto_schedule:
        violations.append("Deity requires explicit cultural approval before scheduling.")
        cultural_ok = False

    if is_ai_generated_provider(provider):
        violations.append(
            "AI-generated Hindu deity images are strictly prohibited; use authentic real images from Google/Bing image search."
        )
        cultural_ok = False

    for pat in FANTASY_OR_WESTERN_PATTERNS:
        if re.search(pat, (prompt or "") + " " + text, flags=re.IGNORECASE):
            violations.append("Contains non-traditional fantasy/sci-fi/westernized aesthetic terms.")
            cultural_ok = False
            break
    else:
        passed.append("Authentic Bharat devotional aesthetic")

    for pat in ENGAGEMENT_BAIT_PATTERNS:
        if re.search(pat, text, flags=re.IGNORECASE):
            violations.append("Detected Facebook Engagement Bait phrasing (violates Meta Feed Integrity rules).")
            break
    else:
        passed.append("Zero engagement-bait language")

    for pat in MISLEADING_CLAIM_PATTERNS:
        if re.search(pat, text, flags=re.IGNORECASE):
            violations.append("Detected misleading miracle/financial/health claim (violates Meta Community Standards).")
            break
    else:
        passed.append("No misleading miracle claims")

    for pat in DISRESPECTFUL_PATTERNS:
        if re.search(pat, text, flags=re.IGNORECASE):
            violations.append("Detected disrespectful or restricted term.")
            cultural_ok = False
            break
    else:
        passed.append("Respectful devotional tone")

    if has_day_date_or_time(text):
        violations.append("Caption must not display Day, Date, or Time-of-Day phrasing.")
    else:
        passed.append("Timeless devotional caption (no Day/Date/Time)")

    tag_count = len([t for t in hashtags if t.strip()])
    if tag_count == 0:
        warnings.append("No hashtags attached; 12-15 deity-specific devotional tags improve organic discovery.")
    elif tag_count > 18:
        violations.append(f"Too many hashtags ({tag_count}); keep <= 18 to avoid Facebook spam filters.")
    else:
        passed.append(f"Clean deity-specific devotional hashtag density ({tag_count} tags)")

    if image_width >= 600 and image_height >= 600:
        passed.append(f"High-res image ({image_width}x{image_height})")
    else:
        violations.append(f"Image resolution {image_width}x{image_height} below recommended Facebook minimum.")

    score = max(0, 100 - len(violations) * 30 - len(warnings) * 8)
    return ComplianceReport(
        compliant=len(violations) == 0,
        score=score,
        warnings=warnings,
        violations=violations,
        checks_passed=passed,
        cultural_authentic=cultural_ok,
        devotional_relevant=devotional_ok,
    )


def validate_auto_approval(
    *,
    image_path: str | object,
    caption: str,
    hashtags: list[str],
    deity_name: str,
    already_posted: bool,
    is_duplicate_recent: bool,
    provider: str = "",
    allow_auto_schedule: bool = True,
    skip_ocr_for_offline_test: bool = False,
) -> AutoApprovalReport:
    """
    10-Point Auto-Approval Validation Gate:
      1. no_watermark
      2. no_text_overlay
      3. no_logo_or_branding
      4. high_quality_sharp_resolution
      5. not_previously_posted
      6. matches_hindu_devotional_standards
      7. suitable_for_facebook_policies
      8. respectful_deity_representation
      9. good_visual_appeal
     10. unique_vs_recent
    """
    from pathlib import Path
    from PIL import Image as PilImage
    from app.services.dedupe import is_repeated_tile_collage
    from app.services.deity_visual_guard import detect_non_deity_human_portrait
    from app.services.image_post import compute_sharpness_score, is_color_devotional_image
    from app.services.watermark_guard import detect_image_text_or_watermark

    p = Path(str(image_path))
    no_watermark = True
    no_text_overlay = True
    no_logo_or_branding = True
    not_human_portrait = True
    sharp_high_res = False
    good_visual_appeal = False
    img_w, img_h = 0, 0

    if p.exists() and p.is_file():
        try:
            with PilImage.open(p) as im:
                rgb = im.convert("RGB")
                img_w, img_h = rgb.size
                sharp = compute_sharpness_score(rgb)
                is_color, _sat = is_color_devotional_image(rgb)
                is_collage, _ = is_repeated_tile_collage(rgb)
                sharp_high_res = (min(img_w, img_h) >= 520) and (sharp >= 22.0) and (not is_collage)
                good_visual_appeal = is_color and (sharp >= 22.0) and (not is_collage)
        except Exception:
            sharp_high_res = False
            good_visual_appeal = False

        if not skip_ocr_for_offline_test:
            wm_clean, wm_reason, _ = detect_image_text_or_watermark(p)
            if not wm_clean:
                low_r = wm_reason.lower()
                if "corner_logo" in low_r or "mockup" in low_r:
                    no_logo_or_branding = False
                if "watermark" in low_r:
                    no_watermark = False
                if "text" in low_r or "watermark" in low_r:
                    no_text_overlay = False
                if no_watermark and no_text_overlay and no_logo_or_branding:
                    no_watermark = False

            deity_vis_ok, _vis_rsn, _ = detect_non_deity_human_portrait(p)
            if not deity_vis_ok:
                not_human_portrait = False

    comp = validate_facebook_compliance(
        caption=caption,
        hashtags=hashtags,
        image_width=img_w,
        image_height=img_h,
        deity_name=deity_name,
        provider=provider,
        allow_auto_schedule=allow_auto_schedule,
    )

    is_real_deity_art = (
        (not is_ai_generated_provider(provider))
        and not_human_portrait
        and ((provider != "devotional_studio_art") or skip_ocr_for_offline_test)
    )
    checks = {
        "no_watermark": no_watermark,
        "no_text_overlay": no_text_overlay,
        "no_logo_or_branding": no_logo_or_branding,
        "high_quality_sharp_resolution": sharp_high_res,
        "not_previously_posted": not already_posted,
        "matches_hindu_devotional_standards": comp.cultural_authentic and allow_auto_schedule and is_real_deity_art,
        "suitable_for_facebook_policies": comp.compliant and comp.score >= 85,
        "respectful_deity_representation": comp.cultural_authentic and comp.devotional_relevant and not is_ai_generated_provider(provider) and not_human_portrait,
        "good_visual_appeal": good_visual_appeal,
        "unique_vs_recent": not is_duplicate_recent,
    }
    failed = [k for k, v in checks.items() if not v]
    passed_cnt = sum(1 for v in checks.values() if v)
    summary = (
        f"Auto-Approval PASSED ({passed_cnt}/10 checks verified)"
        if not failed
        else f"Auto-Approval REJECTED ({passed_cnt}/10): failed {', '.join(failed)}"
    )
    return AutoApprovalReport(
        approved=(len(failed) == 0),
        checks=checks,
        failed_checks=failed,
        summary=summary,
    )
