from __future__ import annotations

import os
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient

# Use isolated temp DB for tests
_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp.name).as_posix()}"

from app.main import app  # noqa: E402
from app.services.image_providers.fallback_art import CuratedFallbackProvider  # noqa: E402
from app.routers import generate as generate_router  # noqa: E402


def test_health_and_catalogue():
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        deities = client.get("/api/deities").json()
        assert len(deities) >= 40
        ids = [d["id"] for d in deities[:8]]
        assert ids[:3] == ["krishna", "rama", "hanuman"]

        hanuman_search = client.get("/api/deities?q=hanuman").json()
        assert any(d["id"] == "hanuman" for d in hanuman_search)

        occasions = client.get("/api/occasions").json()
        assert len(occasions) >= 20


def test_respectful_prompt_guard_and_generation():
    # Force fast deterministic offline provider in tests
    orig = list(generate_router.PROVIDERS)
    generate_router.PROVIDERS[:] = [CuratedFallbackProvider()]
    try:
        with TestClient(app) as client:
            bad = client.post(
                "/api/generate",
                json={
                    "deity_id": "hanuman",
                    "extra_prompt": "funny meme parody",
                },
            )
            assert bad.status_code == 400

            ok = client.post(
                "/api/generate",
                json={
                    "deity_id": "hanuman",
                    "occasion_id": "tuesday_hanuman",
                    "style": "Traditional Tanjore",
                    "size": "1080x1080",
                    "language": "Telugu",
                    "add_frame": True,
                    "add_mantra_overlay": True,
                },
            )
            assert ok.status_code == 200
            payload = ok.json()
            assert payload["deity_id"] == "hanuman"
            assert payload["image_url"].startswith("/media/generated/")
            assert len(payload["hashtags"]) >= 5
            assert "ॐ श्री हनुमते नमः" in payload["caption"]

            # History & update
            hist = client.get("/api/generations").json()
            assert any(h["id"] == payload["id"] for h in hist)

            upd = client.patch(
                f"/api/generations/{payload['id']}",
                json={"caption": "Updated Jai Hanuman caption 🙏"},
            )
            assert upd.status_code == 200
            assert upd.json()["caption"] == "Updated Jai Hanuman caption 🙏"

            # Export ZIP
            z = client.get(f"/api/generations/{payload['id']}/export")
            assert z.status_code == 200
            assert z.headers["content-type"] == "application/zip"

            # Schedule post
            pages = client.get("/api/facebook/pages").json()
            assert len(pages) >= 1
            sched = client.post(
                "/api/facebook/schedule",
                json={
                    "generation_id": payload["id"],
                    "page_id": pages[0]["id"],
                    "scheduled_at": "2027-01-01T06:00:00Z",
                },
            )
            assert sched.status_code == 200
            assert sched.json()["status"] == "scheduled"

            # Reference image paste/refine endpoint (fast generation)
            import io
            from PIL import Image as PilImage

            buf = io.BytesIO()
            PilImage.new("RGB", (320, 400), (14, 116, 204)).save(buf, format="JPEG")
            buf.seek(0)
            ref_resp = client.post(
                "/api/generate/with-reference",
                files={"reference_image": ("pasted.jpg", buf.getvalue(), "image/jpeg")},
                data={
                    "deity_id": "lakshmi",
                    "occasion_id": "friday_lakshmi",
                    "style": "Traditional Tanjore",
                    "size": "1080x1350",
                    "language": "Telugu",
                    "reference_mode": "refine",
                    "add_frame": "true",
                },
            )
            assert ref_resp.status_code == 200
            ref_json = ref_resp.json()
            assert ref_json["provider"] == "reference_refined"
            assert ref_json["deity_id"] == "lakshmi"
            assert "అమ్మవారు" in ref_json["caption"] or "Lakshmi" in ref_json["caption"]

            # 10-post Unique Lord Batch + 4-layer Deduplication + FB Policy + IST Scheduling
            batch_resp = client.post(
                "/api/batch/generate",
                json={
                    "count": 10,
                    "language": "Telugu",
                    "size": "1080x1350",
                    "use_fast_offline": True,
                },
            )
            assert batch_resp.status_code == 200
            batch = batch_resp.json()
            assert batch["count"] == 10
            deity_ids = [item["deity_id"] for item in batch["items"]]
            assert len(set(deity_ids)) == 10  # All 10 deities are distinct
            # Held deities (Sri Rama Darbar & Navagraha) MUST NOT appear in auto-batch
            assert "rama_darbar" not in deity_ids
            assert "navagraha" not in deity_ids
            # Already-used deities (lakshmi / hanuman from earlier in this test) should be avoided when fresh deities exist
            assert "lakshmi" not in deity_ids
            assert all(item["compliance_score"] >= 90 for item in batch["items"])
            assert all(len(item["hashtags"]) >= 12 for item in batch["items"])
            assert all(item["approval_status"] == "pending_review" for item in batch["items"])
            assert len(batch["suggested_slots"]) == 10

            # Replace image on a review item with a distinct high-contrast authentic image
            from PIL import ImageDraw as PilDraw

            buf2 = io.BytesIO()
            img_unique = PilImage.new("RGB", (640, 800), (25, 45, 110))
            drw = PilDraw.Draw(img_unique)
            drw.rectangle([0, 0, 640, 260], fill=(240, 195, 60))
            drw.ellipse([140, 180, 500, 540], fill=(255, 250, 240), outline=(180, 30, 50), width=14)
            drw.polygon([(320, 220), (440, 480), (200, 480)], fill=(20, 110, 200))
            img_unique.save(buf2, format="JPEG", quality=92)
            first_id = batch["items"][0]["id"]
            rep_ok = client.post(
                f"/api/batch/{first_id}/replace-image",
                files={"file": ("authentic.jpg", buf2.getvalue(), "image/jpeg")},
                data={"style": "Traditional Tanjore", "save_to_library": "false"},
            )
            assert rep_ok.status_code == 200
            assert rep_ok.json()["provider"] == "replaced_reference"

            # Replacing a SECOND item with the exact same image MUST be rejected as duplicate (409)
            second_id = batch["items"][1]["id"]
            rep_dup = client.post(
                f"/api/batch/{second_id}/replace-image",
                files={"file": ("duplicate.jpg", buf2.getvalue(), "image/jpeg")},
                data={"style": "Traditional Tanjore", "save_to_library": "false"},
            )
            assert rep_dup.status_code == 409

            # Verify IST slot hours strictly stay within 10:00 PM IST – Next Day 10:00 AM IST
            from datetime import datetime
            from app.services.batch_engine import IST

            for slot in batch["suggested_slots"]:
                dt_ist = datetime.fromisoformat(slot["scheduled_at_utc"]).astimezone(IST)
                mins = dt_ist.hour * 60 + dt_ist.minute
                assert mins >= 22 * 60 or mins < 10 * 60  # 10:00 PM IST to Next Day 10:00 AM IST

            # Approve all 10 & schedule into IST slots
            app_resp = client.post(
                "/api/batch/approve-all",
                json={"page_id": pages[0]["id"]},
            )
            assert app_resp.status_code == 200
            assert app_resp.json()["scheduled_count"] == 10

            # Toggle continuous daily auto-mode
            auto_resp = client.put(
                "/api/batch/auto-mode",
                json={"enabled": True, "auto_approve": False, "page_id": pages[0]["id"], "language": "Telugu", "size": "1080x1350"},
            )
            assert auto_resp.status_code == 200
            assert auto_resp.json()["auto_mode"]["enabled"] is True

            # Verify E:\DevotionalImages & curated reference library indexing
            refs_resp = client.get("/api/batch/references")
            assert refs_resp.status_code == 200
            refs_json = refs_resp.json()
            assert refs_json["total"] >= 3
            assert refs_json["by_deity"].get("ganesha", 0) >= 1
            assert len(refs_json.get("sources_catalog", [])) >= 3
            assert refs_json["items"][0]["preview_url"].startswith("/api/batch/references/image?")
            # Path traversal must be blocked cleanly (400)
            bad_img = client.get("/api/batch/references/image?path=../../Windows/win.ini")
            assert bad_img.status_code == 400
            # Valid reference thumbnail serves image bytes
            ok_img = client.get(refs_json["items"][0]["preview_url"])
            assert ok_img.status_code == 200

            # Verify download status endpoint works
            dl_stat = client.get("/api/batch/references/download/status")
            assert dl_stat.status_code == 200
            assert "status" in dl_stat.json()

            # Verify live background scheduler monitor & manual check_due trigger
            sched_live = client.get("/api/batch/scheduler/live")
            assert sched_live.status_code == 200
            sl_json = sched_live.json()
            assert sl_json["scheduler_running"] is True
            assert len(sl_json["active_run"]["steps"]) == 6
            assert sl_json["scheduled_count"] >= 1
            assert sl_json["next_due_post"] is not None
            assert "auto_cycle" in sl_json
            assert sl_json["auto_cycle"]["batch_size"] == 10
            chk_now = client.post("/api/batch/scheduler/run-now", json={"mode": "check_due"})
            assert chk_now.status_code == 200
            stop_cyc = client.post("/api/batch/scheduler/auto-cycle/stop")
            assert stop_cyc.status_code == 200
            assert stop_cyc.json()["auto_cycle"]["enabled"] is False
    finally:
        generate_router.PROVIDERS[:] = orig


def test_smart_fb_fit_antiblur_and_wikimedia_guards(tmp_path):
    from PIL import Image as PilImage, ImageDraw as PilDraw, ImageFilter
    from app.services.image_post import compute_sharpness_score, is_color_devotional_image, smart_fit_facebook_canvas
    from app.services.wikimedia_downloader import (
        DEITY_DOWNLOAD_SPEC,
        is_deity_match,
        is_devotional_title_clean,
        is_safe_open_license,
        merge_credits_csv,
    )
    from app.services.reference_library import infer_deity_id_from_path

    # 1. Smart FB Post (1080x1350) and FB Reel (1080x1920) fit from wide landscape input
    wide = PilImage.new("RGB", (1600, 900), (20, 90, 180))
    drw = PilDraw.Draw(wide)
    for x in range(100, 1500, 60):
        drw.rectangle([x, 120, x + 30, 780], fill=(230, 175, 45))

    post_img = smart_fit_facebook_canvas(wide, 1080, 1350)
    assert post_img.size == (1080, 1350)
    reel_img = smart_fit_facebook_canvas(wide, 1080, 1920)
    assert reel_img.size == (1080, 1920)

    # 2. Anti-blur & color devotional detection
    crisp_score = compute_sharpness_score(wide)
    blurred_score = compute_sharpness_score(wide.filter(ImageFilter.GaussianBlur(radius=14)))
    assert crisp_score > blurred_score + 15
    assert is_color_devotional_image(wide)[0] is True
    bw = PilImage.new("RGB", (400, 400), (140, 140, 140))
    assert is_color_devotional_image(bw)[0] is False

    # 3. Wikimedia license & off-topic title filters
    assert is_safe_open_license("Public domain") is True
    assert is_safe_open_license("CC BY-SA 4.0") is True
    assert is_safe_open_license("CC BY-NC 4.0") is False
    assert is_safe_open_license("All rights reserved") is False
    assert is_devotional_title_clean("File:Lord Ganesha Tanjore painting.jpg") is True
    assert is_devotional_title_clean("File:India temple map diagram.jpg") is False
    assert is_devotional_title_clean("File:Hanuman Dhoka palace courtyard.jpg") is False
    assert is_deity_match("hanuman", "File:Hanuman carrying Dronagiri painting.jpg") is True
    assert is_deity_match("hanuman", "File:Oval portrait miniature of Virginie Dunan oil painting.jpg") is False
    assert all(" OR " not in q and "(" not in q for _, _, q in DEITY_DOWNLOAD_SPEC)

    # 4. Non-destructive credits.csv merge
    csv_file = tmp_path / "credits.csv"
    merge_credits_csv(csv_file, [{"file": "a.jpg", "deity_id": "ganesha", "title": "A", "author": "X", "license": "PD", "source_page": "u1", "format": "1080x1350", "sharpness": "60"}])
    merge_credits_csv(csv_file, [{"file": "b.jpg", "deity_id": "shiva", "title": "B", "author": "Y", "license": "CC0", "source_page": "u2", "format": "1080x1920", "sharpness": "72"}])
    content = csv_file.read_text(encoding="utf-8")
    assert "a.jpg" in content and "b.jpg" in content

    # 5. Recursive subfolder -> canonical deity_id mapping
    sub = tmp_path / "Murugan_Kartikeya" / "Murugan_wm_123.jpg"
    assert infer_deity_id_from_path(sub, tmp_path) == "murugan"
    sub2 = tmp_path / "Vithoba" / "Vithoba_wm_456.jpg"
    assert infer_deity_id_from_path(sub2, tmp_path) == "vittala"

    # 6. Pixabay, Unsplash, Google & Bing free-source URL filtering (Wiki/Wikipedia strictly excluded)
    from app.services.free_sources_downloader import (
        DEFAULT_SOURCES,
        FREE_SOURCE_CATALOG,
        build_source_search_url,
        is_free_unwatermarked_url,
        page_has_bot_challenge,
        upgrade_image_url_resolution,
    )

    assert "wikimedia" not in FREE_SOURCE_CATALOG
    assert "wikimedia" not in DEFAULT_SOURCES
    assert "google_images" in FREE_SOURCE_CATALOG
    assert "bing_images" in FREE_SOURCE_CATALOG
    assert "pixabay_images" in FREE_SOURCE_CATALOG
    assert "pixabay_photos" in FREE_SOURCE_CATALOG
    assert "unsplash" in FREE_SOURCE_CATALOG
    assert is_free_unwatermarked_url("https://upload.wikimedia.org/wikipedia/commons/a/ab/Ganesha.jpg", "bing_images") is False
    assert is_free_unwatermarked_url("https://en.wikipedia.org/wiki/File:Shiva.jpg", "google_images") is False
    assert is_free_unwatermarked_url("https://commons.wikimedia.org/wiki/File:Hanuman.jpg", "bing_images") is False
    assert is_free_unwatermarked_url("https://example.org/AdobeStock_12345.jpg", "bing_images") is False
    assert is_free_unwatermarked_url("https://cdn.pixabay.com/photo/2023/01/01/ganesha_640.jpg", "pixabay_images") is True
    assert is_free_unwatermarked_url("https://media.istockphoto.com/id/1234/photo.jpg", "pixabay_images") is False
    assert is_free_unwatermarked_url("https://images.unsplash.com/photo-1582510003544-4d00b7f74220?w=400", "unsplash") is True
    assert is_free_unwatermarked_url("https://plus.unsplash.com/premium_photo-123", "unsplash") is False

    up_px = upgrade_image_url_resolution("https://cdn.pixabay.com/photo/2023/01/01/ganesha_640.jpg", "pixabay_images")
    assert "_1280.jpg" in up_px
    up_un = upgrade_image_url_resolution("https://images.unsplash.com/photo-1582510003544-4d00b7f74220?w=400", "unsplash")
    assert "w=1400" in up_un
    assert "pixabay.com/images/search/" in build_source_search_url("pixabay_images", "lord ganesha", "lord-ganesha")
    assert "?pagi=3" in build_source_search_url("pixabay_photos", "lord ganesha", "lord-ganesha", page_num=3)
    assert "unsplash.com/s/photos/lord-ganesha?page=2" in build_source_search_url("unsplash", "lord ganesha", "lord-ganesha", page_num=2)
    assert page_has_bot_challenge("Just a moment...", "Verify you are human") is True
    assert page_has_bot_challenge("Hindu God Photos - Pixabay", "Free devotional images") is False

    # 7. Full _process_and_save_image refinement + deduplication test
    import io
    from app.services.free_sources_downloader import _process_and_save_image

    img_buf = io.BytesIO()
    wide.save(img_buf, format="JPEG", quality=92)
    shas: set[str] = set()
    dhs: list[str] = []
    credits: list[dict[str, str]] = []
    saved_item = _process_and_save_image(
        raw_bytes=img_buf.getvalue(),
        folder_name="Ganesha",
        deity_id="ganesha",
        source_id="pixabay_images",
        title="Lord Ganesha devotional artwork",
        author="Pixabay Artist",
        license_name="Pixabay Content License (Free)",
        page_url="https://pixabay.com/images/search/lord%20ganesha/",
        target_w=1080,
        target_h=1350,
        target_format="1080x1350",
        root_dir=tmp_path,
        known_shas=shas,
        known_dhashes=dhs,
        credit_rows=credits,
    )
    assert isinstance(saved_item, dict)
    assert saved_item["deity_id"] == "ganesha"
    assert (tmp_path / saved_item["rel_path"]).exists()
    # Second identical save must be rejected as duplicate
    dup_res = _process_and_save_image(
        raw_bytes=img_buf.getvalue(),
        folder_name="Ganesha",
        deity_id="ganesha",
        source_id="pixabay_images",
        title="Lord Ganesha duplicate",
        author="Pixabay Artist",
        license_name="Pixabay Content License (Free)",
        page_url="https://pixabay.com/images/search/lord%20ganesha/",
        target_w=1080,
        target_h=1350,
        target_format="1080x1350",
        root_dir=tmp_path,
        known_shas=shas,
        known_dhashes=dhs,
        credit_rows=credits,
    )
    assert dup_res == "duplicate"


def test_strict_deity_validation_and_google_bing_sources():
    from app.services.free_sources_downloader import (
        FREE_SOURCE_CATALOG,
        build_source_search_url,
        has_conflicting_deity,
        is_free_unwatermarked_url,
        page_has_bot_challenge,
        validate_candidate_deity_match,
    )

    assert "google_images" in FREE_SOURCE_CATALOG
    assert "bing_images" in FREE_SOURCE_CATALOG

    g_url = build_source_search_url("google_images", "sri dattatreya swamy hd wallpaper", "sri-dattatreya")
    assert "google.com/search?tbm=isch&udm=2" in g_url
    assert "dattatreya" in g_url.lower()

    b_url = build_source_search_url("bing_images", "sri lakshmi narasimha swamy", "lakshmi-narasimha", page_num=2)
    assert "bing.com/images/search?" in b_url
    assert "first=29" in b_url

    # Honest bot-check detection on Google /sorry/
    assert page_has_bot_challenge("Sorry...", "Our systems have detected unusual traffic", "https://www.google.com/sorry/index") is True

    # Watermark / e-commerce / low-res thumb blocking
    assert is_free_unwatermarked_url("https://example.org/dattatreya_hd.jpg", "google_images") is True
    assert is_free_unwatermarked_url("https://encrypted-tbn0.gstatic.com/images?q=tbn:123", "google_images") is False
    assert is_free_unwatermarked_url("https://m.media-amazon.com/images/I/frame.jpg", "google_images") is False
    assert is_free_unwatermarked_url("https://www.shutterstock.com/image-photo/god.jpg", "bing_images") is False

    # Valid exact Hindu God matches
    assert validate_candidate_deity_match("dattatreya", "Sri Dattatreya Swamy Traditional Painting HD")[0] is True
    assert validate_candidate_deity_match("narasimha", "Sri Lakshmi Narasimha Swamy Temple Darshan")[0] is True
    assert validate_candidate_deity_match("navagraha", "Navagraha Nine Planets Hindu Temple Idols")[0] is True
    assert validate_candidate_deity_match("venkateswara", "Sri Venkateswara Swamy Tirupati Balaji Darshan")[0] is True

    # Generic 'Hindu god' / 'temple' MUST be rejected when target deity keyword is absent
    ok_gen, reason_gen = validate_candidate_deity_match("dattatreya", "Hindu God Temple Statue Worship")
    assert ok_gen is False
    assert reason_gen == "missing_exact_deity_keyword"

    # Cross-deity conflicts MUST be rejected
    assert has_conflicting_deity("dattatreya", "Lord Ganesha Idol Hindu Temple") == "ganesha"
    assert validate_candidate_deity_match("dattatreya", "Dattatreya Ganesha Statue")[0] is False
    assert validate_candidate_deity_match("venkateswara", "Tirupati Hanuman Giant Statue")[0] is False
    assert validate_candidate_deity_match("ayyappa", "Batu Caves Murugan Golden Statue Ayyappa")[0] is False

    # Animals, landscapes, non-Hindu symbols, and e-commerce product frames MUST be rejected
    assert validate_candidate_deity_match("brahma", "Brahma chicken chick in grass")[0] is False
    assert validate_candidate_deity_match("brahma", "Brahma cattle cow bull")[0] is False
    assert validate_candidate_deity_match("kali", "Kali river scenic lake landscape")[0] is False
    assert validate_candidate_deity_match("narasimha", "Narasimha three Christian crosses sky")[0] is False
    assert validate_candidate_deity_match("rama", "Sri Rama Wall Frame Buy Online Amazon")[0] is False


def test_strict_posted_dedupe_and_single_image_collage_guard():
    import io
    from PIL import Image as PilImage, ImageDraw as PilDraw
    from app.db import SessionLocal
    from app.models import ContentLedger, Generation, PostedImageHistory
    from app.services.dedupe import (
        compute_ahash,
        compute_dhash,
        compute_sha256,
        is_image_already_posted,
        is_repeated_tile_collage,
        record_posted_image,
    )
    from app.services.reference_library import scan_all_references

    # 1. Single-image tiled collage detection: 2x2 identical copies MUST be rejected, normal artwork MUST pass
    tile = PilImage.new("RGB", (300, 300), (20, 40, 120))
    td = PilDraw.Draw(tile)
    td.rectangle([20, 20, 280, 110], fill=(240, 180, 40))
    td.ellipse([80, 90, 220, 250], fill=(210, 60, 40), outline=(255, 240, 200), width=8)
    td.line([(30, 270), (270, 50)], fill=(255, 255, 255), width=10)

    collage_2x2 = PilImage.new("RGB", (600, 600))
    for r in range(2):
        for c in range(2):
            collage_2x2.paste(tile, (c * 300, r * 300))
    is_col, col_reason = is_repeated_tile_collage(collage_2x2)
    assert is_col is True
    assert "repeated" in col_reason.lower()

    # Normal single-subject artwork with natural temple arch symmetry MUST NOT be flagged
    single_art = PilImage.new("RGB", (600, 750), (25, 60, 130))
    sd = PilDraw.Draw(single_art)
    sd.ellipse([100, 80, 500, 620], fill=(235, 170, 45), outline=(255, 245, 220), width=12)
    sd.rectangle([220, 260, 380, 580], fill=(180, 35, 55))
    sd.polygon([(300, 110), (370, 250), (230, 250)], fill=(255, 220, 90))
    is_col_single, _ = is_repeated_tile_collage(single_art)
    assert is_col_single is False

    # 2. Strict posted image exclusion from /api/batch/references, /api/batch/review, and /api/facebook/schedule
    with TestClient(app) as client:
        before_refs = client.get("/api/batch/references").json()
        assert before_refs["total"] >= 1
        sample_ref = scan_all_references()[0]

        db = SessionLocal()
        try:
            # Record sample_ref as permanently posted on Facebook
            record_posted_image(
                db,
                post_id=999001,
                generation_id=None,
                deity_id=sample_ref.deity_id,
                image_path="posted_sample.jpg",
                sha256=sample_ref.sha256,
                dhash=sample_ref.dhash,
                ahash=sample_ref.ahash,
                source_ref_sha256=sample_ref.sha256,
                source_ref_path=sample_ref.filename,
                fb_post_id="edge_test_posted_1",
            )
            hit, reason = is_image_already_posted(db, sha256=sample_ref.sha256)
            assert hit is True
            assert "already-posted" in reason.lower() or "posted" in reason.lower()

            # Create a pending_review generation using that exact posted image hash -> /api/batch/review must exclude it!
            dup_gen = Generation(
                deity_id=sample_ref.deity_id,
                style="Traditional Tanjore",
                size="1080x1350",
                language="Telugu",
                provider="external_ref",
                image_path="",
                caption="Duplicate test caption",
                hashtags="[]",
                status="draft",
                approval_status="pending_review",
                uniqueness_score=100,
                compliance_score=100,
            )
            db.add(dup_gen)
            db.commit()
            db.refresh(dup_gen)
            dup_gen_id = dup_gen.id

            db.add(
                ContentLedger(
                    generation_id=dup_gen_id,
                    deity_id=sample_ref.deity_id,
                    image_sha256=sample_ref.sha256,
                    image_dhash=sample_ref.dhash,
                    image_ahash=sample_ref.ahash,
                    source_ref_sha256=sample_ref.sha256,
                    source_ref_path=sample_ref.filename,
                    caption_text="Duplicate test caption",
                    hashtags_json="[]",
                    status="queued",
                )
            )
            db.commit()
        finally:
            db.close()

        # Candidate list MUST exclude the posted reference
        after_refs = client.get("/api/batch/references").json()
        assert after_refs["excluded_posted_count"] >= 1
        assert all(item["filename"] != sample_ref.filename for item in after_refs["items"])

        # Review queue MUST automatically filter out the already-posted generation
        rev = client.get("/api/batch/review").json()
        assert all(item["id"] != dup_gen_id for item in rev["items"])

        # Scheduling or posting that already-posted image MUST fail with 409 Conflict
        pages = client.get("/api/facebook/pages").json()
        sched_dup = client.post(
            "/api/facebook/schedule",
            json={
                "generation_id": dup_gen_id,
                "page_id": pages[0]["id"],
                "scheduled_at": "2027-02-01T06:00:00Z",
            },
        )
        assert sched_dup.status_code == 409

        # Permanent posted history endpoint MUST report the tracked image
        hist = client.get("/api/batch/posted-history").json()
        assert hist["total"] >= 1
        assert any(it["fb_post_id"] == "edge_test_posted_1" for it in hist["items"])


def test_ist_overnight_scheduler_window_10pm_to_10am():
    from datetime import datetime, timezone
    from app.db import SessionLocal
    from app.services.batch_engine import IST, compute_next_ist_slots, is_within_ist_window

    # Boundary checks for 10:00 PM IST (22:00) -> Next Day 10:00 AM IST (10:00)
    def ist_utc(y: int, mo: int, d: int, h: int, m: int) -> datetime:
        return datetime(y, mo, d, h, m, tzinfo=IST).astimezone(timezone.utc)

    assert is_within_ist_window(ist_utc(2026, 12, 3, 21, 59)) is False
    assert is_within_ist_window(ist_utc(2026, 12, 3, 22, 0)) is True
    assert is_within_ist_window(ist_utc(2026, 12, 3, 23, 45)) is True
    assert is_within_ist_window(ist_utc(2026, 12, 4, 0, 0)) is True
    assert is_within_ist_window(ist_utc(2026, 12, 4, 4, 30)) is True
    assert is_within_ist_window(ist_utc(2026, 12, 4, 9, 59)) is True
    assert is_within_ist_window(ist_utc(2026, 12, 4, 10, 0)) is False
    assert is_within_ist_window(ist_utc(2026, 12, 4, 15, 0)) is False

    # Slot computation from daytime (2:00 PM IST), late night (10:05 PM IST), and early morning (3:00 AM IST)
    db = SessionLocal()
    try:
        for start_ref in [
            ist_utc(2026, 12, 3, 14, 0),
            ist_utc(2026, 12, 3, 22, 5),
            ist_utc(2026, 12, 4, 3, 0),
        ]:
            slots = compute_next_ist_slots(db, count=6, start_from=start_ref, ignore_existing=True)
            assert len(slots) == 6
            for dt_utc, _label in slots:
                assert is_within_ist_window(dt_utc) is True
                assert dt_utc > start_ref
    finally:
        db.close()

    with TestClient(app) as client:
        live = client.get("/api/batch/scheduler/live").json()
        assert live["active_window"]["start_ist"] == "22:00"
        assert live["active_window"]["end_ist"] == "10:00"
        assert "10:00 PM IST" in live["active_window"]["label"]
        assert "10:00 AM IST" in live["active_window"]["label"]
        assert live["auto_cycle"]["window_start_ist"] == "22:00"
        assert live["auto_cycle"]["window_end_ist"] == "10:00"


def test_mirror_and_center_crop_dedupe_and_deity_rebalance(tmp_path):
    from PIL import Image as PilImage, ImageDraw as PilDraw, ImageOps
    from app.config import GENERATED_DIR
    from app.db import SessionLocal
    from app.services.dedupe import (
        compute_ahash,
        compute_center_dhash,
        compute_dhash,
        compute_mirror_dhash,
        compute_sha256,
        is_image_already_posted,
        record_posted_image,
    )

    # Create asymmetric devotional-style image so mirror dHash differs from normal dHash
    img = PilImage.new("RGB", (600, 750), (20, 40, 110))
    d = PilDraw.Draw(img)
    d.rectangle([40, 60, 260, 420], fill=(240, 185, 45))
    d.ellipse([280, 240, 560, 620], fill=(210, 55, 40), outline=(255, 245, 210), width=12)
    d.polygon([(120, 460), (280, 690), (60, 690)], fill=(40, 180, 120))

    fname = "test_mirror_dedupe_orig.jpg"
    orig_path = GENERATED_DIR / fname
    img.save(orig_path, format="JPEG", quality=94)

    mirrored = ImageOps.mirror(img)
    mir_sha = compute_sha256(mirrored.tobytes())
    mir_dh = compute_dhash(mirrored)
    mir_ah = compute_ahash(mirrored)
    mir_mdh = compute_mirror_dhash(mirrored)
    mir_cdh = compute_center_dhash(mirrored)

    db = SessionLocal()
    try:
        raw = orig_path.read_bytes()
        record_posted_image(
            db,
            post_id=999002,
            generation_id=None,
            deity_id="shiva",
            image_path=fname,
            sha256=compute_sha256(raw),
            dhash=compute_dhash(img),
            ahash=compute_ahash(img),
            fb_post_id="edge_mirror_test",
        )
        hit, reason = is_image_already_posted(
            db,
            sha256=mir_sha,
            dhash=mir_dh,
            ahash=mir_ah,
            mirror_dhash=mir_mdh,
            center_dhash=mir_cdh,
        )
        assert hit is True
        assert "mirror" in reason.lower() or "visual" in reason.lower() or "cropped" in reason.lower()
    finally:
        db.close()
        orig_path.unlink(missing_ok=True)


def test_zero_text_and_watermark_guard(tmp_path):
    import io
    from PIL import Image as PilImage, ImageDraw as PilDraw
    from app.services.free_sources_downloader import _process_and_save_image
    from app.services.image_providers.fallback_art import _find_font
    from app.services.watermark_guard import detect_image_text_or_watermark

    # 1. Clean artwork with ZERO text must pass
    clean = PilImage.new("RGB", (800, 1000), (24, 52, 118))
    cd = PilDraw.Draw(clean)
    cd.ellipse([160, 140, 640, 620], fill=(235, 185, 55), outline=(190, 50, 40), width=16)
    cd.polygon([(400, 220), (560, 740), (240, 740)], fill=(185, 45, 55))
    cd.ellipse([260, 560, 540, 840], fill=(40, 130, 195))
    ok_clean, reason_clean, _ = detect_image_text_or_watermark(clean)
    assert ok_clean is True, f"Clean artwork falsely flagged: {reason_clean}"

    # 2. Image containing watermark / gallery text MUST be rejected
    wm_img = clean.copy()
    wd = PilDraw.Draw(wm_img)
    font = _find_font(42, bold=True)
    wd.text((160, 440), "Thevar Art Gallery", fill=(255, 255, 255), font=font)
    wd.text((180, 860), "www.example.com", fill=(255, 240, 180), font=font)
    ok_wm, reason_wm, _ = detect_image_text_or_watermark(wm_img)
    assert ok_wm is False
    assert "watermark" in reason_wm.lower() or "text" in reason_wm.lower()

    # 3. Poster-frame white-border product mockup MUST be rejected
    mockup = PilImage.new("RGB", (800, 1000), (255, 255, 255))
    md = PilDraw.Draw(mockup)
    md.rectangle([150, 100, 650, 900], fill=(40, 30, 35))
    md.ellipse([240, 240, 560, 720], fill=(225, 170, 50))
    ok_mock, reason_mock, _ = detect_image_text_or_watermark(mockup)
    assert ok_mock is False
    assert "mockup" in reason_mock.lower()

    # 4. _process_and_save_image MUST reject watermarked bytes before saving to disk
    buf = io.BytesIO()
    wm_img.save(buf, format="JPEG", quality=94)
    res = _process_and_save_image(
        raw_bytes=buf.getvalue(),
        folder_name="Lakshmi",
        deity_id="lakshmi",
        source_id="google_images",
        title="Goddess Lakshmi painting",
        author="Test",
        license_name="Test",
        page_url="https://example.org/lakshmi",
        target_w=1080,
        target_h=1350,
        target_format="1080x1350",
        root_dir=tmp_path,
        known_shas=set(),
        known_dhashes=[],
        credit_rows=[],
    )
    assert res == "watermarked_or_text"


def test_window_end_auto_shutdown_guard():
    from app.services.scheduler import should_trigger_window_end_shutdown

    # Must NOT shut down if started during daytime for manual testing (never entered active window)
    assert (
        should_trigger_window_end_shutdown(
            auto_shutdown_enabled=True,
            respect_ist_window=True,
            saw_active_window=False,
            is_active_now=False,
            has_inflight_post=False,
            has_inflight_download=False,
        )
        is False
    )

    # Must NOT shut down while inside active window or while any post/download is still running
    assert (
        should_trigger_window_end_shutdown(
            auto_shutdown_enabled=True,
            respect_ist_window=True,
            saw_active_window=True,
            is_active_now=True,
            has_inflight_post=False,
            has_inflight_download=False,
        )
        is False
    )
    assert (
        should_trigger_window_end_shutdown(
            auto_shutdown_enabled=True,
            respect_ist_window=True,
            saw_active_window=True,
            is_active_now=False,
            has_inflight_post=True,
            has_inflight_download=False,
        )
        is False
    )
    assert (
        should_trigger_window_end_shutdown(
            auto_shutdown_enabled=True,
            respect_ist_window=True,
            saw_active_window=True,
            is_active_now=False,
            has_inflight_post=False,
            has_inflight_download=True,
        )
        is False
    )

    # Must NOT shut down when toggle is OFF or 24/7 mode is active
    assert (
        should_trigger_window_end_shutdown(
            auto_shutdown_enabled=False,
            respect_ist_window=True,
            saw_active_window=True,
            is_active_now=False,
            has_inflight_post=False,
            has_inflight_download=False,
        )
        is False
    )

    # MUST trigger clean shutdown once active window ended AND all in-flight jobs finished
    assert (
        should_trigger_window_end_shutdown(
            auto_shutdown_enabled=True,
            respect_ist_window=True,
            saw_active_window=True,
            is_active_now=False,
            has_inflight_post=False,
            has_inflight_download=False,
        )
        is True
    )


def test_timeless_caption_deity_hashtags_and_10point_auto_approval(tmp_path):
    import asyncio
    from PIL import Image as PilImage, ImageDraw as PilDraw
    from app.db import SessionLocal
    from app.models import Deity, Occasion
    from app.services.caption import generate_caption_and_hashtags, strip_day_date_time_text
    from app.services.compliance import has_day_date_or_time, validate_auto_approval
    from app.services.hashtags import BLOCKED_GENERIC_OR_TIME_TAGS
    from app.services.image_providers.fallback_art import _find_font

    db = SessionLocal()
    try:
        narasimha = db.get(Deity, "narasimha")
        dattatreya = db.get(Deity, "dattatreya")
        occ = db.get(Occasion, "tuesday_hanuman")
        assert narasimha is not None and dattatreya is not None

        for lang in ("Telugu", "English"):
            cap, tags = asyncio.run(
                generate_caption_and_hashtags(
                    deity=narasimha,
                    occasion=occ,
                    language=lang,
                    hashtag_count=13,
                )
            )
            assert has_day_date_or_time(cap) is False, f"Day/Date/Time leaked into {lang} caption: {cap}"
            assert len(tags) >= 12
            low_tags = {t.lower() for t in tags}
            assert low_tags.isdisjoint(BLOCKED_GENERIC_OR_TIME_TAGS), f"Blocked generic/time tags leaked: {low_tags & BLOCKED_GENERIC_OR_TIME_TAGS}"
            assert any("narasimha" in t for t in low_tags)

        # Sanitizer must strip explicit Day, Date, and Time tokens cleanly
        scrubbed = strip_day_date_time_text("Good Morning! Monday 12/12/2026 10:00 AM IST శుభోదయం జై శ్రీ రామ్ 🙏")
        assert has_day_date_or_time(scrubbed) is False
        assert "జై శ్రీ రామ్" in scrubbed

        # Build a clean high-res vibrant artwork image & a watermarked image
        clean_fp = tmp_path / "clean_deity.jpg"
        clean_im = PilImage.new("RGB", (800, 1000), (20, 48, 120))
        drw = PilDraw.Draw(clean_im)
        drw.ellipse([160, 140, 640, 620], fill=(238, 185, 48), outline=(190, 45, 40), width=14)
        drw.polygon([(400, 220), (570, 760), (230, 760)], fill=(195, 45, 55))
        drw.ellipse([260, 560, 540, 840], fill=(35, 130, 195))
        clean_im.save(clean_fp, format="JPEG", quality=94)

        cap_ok, tags_ok = asyncio.run(
            generate_caption_and_hashtags(deity=dattatreya, occasion=None, language="Telugu", hashtag_count=13)
        )
        ok_rep = validate_auto_approval(
            image_path=clean_fp,
            caption=cap_ok,
            hashtags=tags_ok,
            deity_name=dattatreya.name,
            already_posted=False,
            is_duplicate_recent=False,
            provider="external_ref",
            allow_auto_schedule=True,
        )
        assert ok_rep.approved is True, f"10-point Auto-Approval unexpectedly failed: {ok_rep.failed_checks}"
        assert len(ok_rep.checks) == 10

        # Rejects caption with Day/Date/Time
        bad_time_rep = validate_auto_approval(
            image_path=clean_fp,
            caption="Good Morning! Happy Monday " + cap_ok,
            hashtags=tags_ok,
            deity_name=dattatreya.name,
            already_posted=False,
            is_duplicate_recent=False,
            provider="external_ref",
            allow_auto_schedule=True,
        )
        assert bad_time_rep.approved is False
        assert "suitable_for_facebook_policies" in bad_time_rep.failed_checks

        # Rejects watermarked image
        wm_fp = tmp_path / "watermarked_deity.jpg"
        wm_im = clean_im.copy()
        wdrw = PilDraw.Draw(wm_im)
        wdrw.text((150, 440), "Sample Gallery Logo", fill=(255, 255, 255), font=_find_font(44, bold=True))
        wm_im.save(wm_fp, format="JPEG", quality=94)
        bad_wm_rep = validate_auto_approval(
            image_path=wm_fp,
            caption=cap_ok,
            hashtags=tags_ok,
            deity_name=dattatreya.name,
            already_posted=False,
            is_duplicate_recent=False,
            provider="external_ref",
            allow_auto_schedule=True,
        )
        assert bad_wm_rep.approved is False
        assert "no_text_overlay" in bad_wm_rep.failed_checks or "no_watermark" in bad_wm_rep.failed_checks

        # Rejects already-posted image
        bad_dup_rep = validate_auto_approval(
            image_path=clean_fp,
            caption=cap_ok,
            hashtags=tags_ok,
            deity_name=dattatreya.name,
            already_posted=True,
            is_duplicate_recent=False,
            provider="external_ref",
            allow_auto_schedule=True,
        )
        assert bad_dup_rep.approved is False
        assert "not_previously_posted" in bad_dup_rep.failed_checks
    finally:
        db.close()


def test_facebook_composer_submit_status_classifier():
    from app.services.facebook_browser import classify_composer_submit_status

    # 1. Exact 07:44 AM failure scenario: 'Posting' spinner frozen + 'You are currently offline. Refresh' toast
    offline_st = classify_composer_submit_status(
        page_text="Create post\nPreview\nPosting\nYou are currently offline. Refresh",
        dialog_texts=["Create post\nUploaded media"],
        online=True,
        has_posting_overlay=True,
    )
    assert offline_st["is_offline"] is True
    assert offline_st["is_submitting"] is True
    assert offline_st["composer_open"] is True
    assert "offline" in offline_st["reason"].lower()

    # 2. Browser navigator.onLine=False even without toast text
    nav_off = classify_composer_submit_status(
        page_text="Create post\nPosting",
        dialog_texts=["Create post"],
        online=False,
        has_posting_overlay=False,
    )
    assert nav_off["is_offline"] is True
    assert nav_off["is_submitting"] is True

    # 3. Normal active submit (online) — must report is_submitting=True so Post is never double-clicked
    submitting = classify_composer_submit_status(
        page_text="Create post\nPreview\nPosting",
        dialog_texts=["Create post\nUploaded media"],
        online=True,
        has_posting_overlay=True,
    )
    assert submitting["is_offline"] is False
    assert submitting["has_submit_error"] is False
    assert submitting["is_submitting"] is True
    assert submitting["composer_open"] is True

    # 4. Explicit Facebook submit failure banner
    err_st = classify_composer_submit_status(
        page_text="Create post\nYour post couldn't be shared. Please try again.",
        dialog_texts=["Create post"],
        online=True,
        has_posting_overlay=False,
    )
    assert err_st["is_offline"] is False
    assert err_st["has_submit_error"] is True
    assert err_st["composer_open"] is True

    # 5. Cleanly closed composer back on Page feed
    closed_st = classify_composer_submit_status(
        page_text="Devotional Page\nPosts\nFilters\nJust now",
        dialog_texts=[],
        online=True,
        has_posting_overlay=False,
    )
    assert closed_st["is_offline"] is False
    assert closed_st["is_submitting"] is False
    assert closed_st["composer_open"] is False


def test_one_day_schedule_override_and_auto_revert():
    from datetime import datetime, timezone
    from app.services.batch_engine import IST
    from app.services.scheduler import resolve_effective_ist_window

    def ist_utc(y: int, mo: int, d: int, h: int, m: int) -> datetime:
        return datetime(y, mo, d, h, m, tzinfo=IST).astimezone(timezone.utc)

    # Before 1:10 PM IST on override day (12:50 PM): override applies, waiting for 1:10 PM
    pre = resolve_effective_ist_window(
        ist_utc(2026, 12, 12, 12, 50),
        normal_start_ist="22:00",
        normal_end_ist="10:00",
        override_date_ist="2026-12-12",
        override_start_ist="13:10",
        override_end_ist="20:00",
    )
    assert pre["is_override_active"] is True
    assert pre["override_expired"] is False
    assert pre["is_active_now"] is False
    assert pre["start_ist"] == "13:10"
    assert pre["end_ist"] == "20:00"

    # During today's override (1:10 PM and 7:59 PM IST): active!
    for hh, mm in ((13, 10), (15, 30), (19, 59)):
        during = resolve_effective_ist_window(
            ist_utc(2026, 12, 12, hh, mm),
            normal_start_ist="22:00",
            normal_end_ist="10:00",
            override_date_ist="2026-12-12",
            override_start_ist="13:10",
            override_end_ist="20:00",
        )
        assert during["is_override_active"] is True
        assert during["is_active_now"] is True

    # At 8:00 PM IST today (20:00): override expires and automatically reverts to normal 22:00–10:00 IST!
    after_8pm = resolve_effective_ist_window(
        ist_utc(2026, 12, 12, 20, 0),
        normal_start_ist="22:00",
        normal_end_ist="10:00",
        override_date_ist="2026-12-12",
        override_start_ist="13:10",
        override_end_ist="20:00",
    )
    assert after_8pm["is_override_active"] is False
    assert after_8pm["override_expired"] is True
    assert after_8pm["is_active_now"] is False
    assert after_8pm["start_ist"] == "22:00"
    assert after_8pm["end_ist"] == "10:00"

    # At 10:00 PM IST tonight (22:00) and tomorrow morning (06:00): normal schedule is active!
    tonight = resolve_effective_ist_window(
        ist_utc(2026, 12, 12, 22, 0),
        normal_start_ist="22:00",
        normal_end_ist="10:00",
        override_date_ist="2026-12-12",
        override_start_ist="13:10",
        override_end_ist="20:00",
    )
    assert tonight["is_override_active"] is False
    assert tonight["is_active_now"] is True

    next_day = resolve_effective_ist_window(
        ist_utc(2026, 12, 13, 14, 0),
        normal_start_ist="22:00",
        normal_end_ist="10:00",
        override_date_ist="2026-12-12",
        override_start_ist="13:10",
        override_end_ist="20:00",
    )
    assert next_day["is_override_active"] is False
    assert next_day["is_active_now"] is False
    assert next_day["start_ist"] == "22:00"


def test_ephemeral_temp_media_cleanup_preserves_dedupe():
    from PIL import Image as PilImage
    from app.config import GENERATED_DIR, TEMP_REF_DIR
    from app.db import SessionLocal
    from app.models import Generation
    from app.services.dedupe import compute_dhash, compute_sha256, is_image_already_posted, record_posted_image
    from app.services.facebook import cleanup_published_temp_media

    tmp_sub = TEMP_REF_DIR / "_test_cleanup_deity"
    tmp_sub.mkdir(parents=True, exist_ok=True)
    tmp_ref = tmp_sub / "tmp_hanuman_ref.jpg"
    tmp_gen = GENERATED_DIR / "_test_cleanup_gen.jpg"

    im = PilImage.new("RGB", (600, 600), (220, 120, 40))
    im.save(tmp_ref, format="JPEG", quality=92)
    im.save(tmp_gen, format="JPEG", quality=92)
    raw = tmp_ref.read_bytes()
    sha = compute_sha256(raw)
    dh = compute_dhash(im)

    db = SessionLocal()
    try:
        gen = Generation(
            deity_id="hanuman",
            style="Traditional Tanjore",
            size="1080x1350",
            language="Telugu",
            provider="curated_library",
            image_path=tmp_gen.name,
            caption="Jai Hanuman 🙏",
            hashtags="[]",
            status="posted",
        )
        db.add(gen)
        db.commit()
        db.refresh(gen)

        record_posted_image(
            db,
            post_id=None,
            generation_id=gen.id,
            deity_id="hanuman",
            image_path=tmp_gen.name,
            sha256=sha,
            dhash=dh,
            ahash=dh,
            source_ref_sha256=sha,
            source_ref_path=str(tmp_ref),
            fb_post_id="test_ephemeral_1",
        )

        res = cleanup_published_temp_media(db, generation=gen, source_ref_path=str(tmp_ref))
        assert len(res["removed"]) == 2
        assert not tmp_gen.exists()
        assert not tmp_ref.exists()

        # Deduplication MUST still block this exact image even after temporary files were deleted!
        already, _reason = is_image_already_posted(db, sha256=sha, dhash=dh, source_ref_sha256=sha)
        assert already is True
    finally:
        tmp_ref.unlink(missing_ok=True)
        tmp_gen.unlink(missing_ok=True)
        if tmp_sub.exists() and not any(tmp_sub.iterdir()):
            tmp_sub.rmdir()
        db.close()


def test_memory_guard_and_health_telemetry():
    from app.services.memory_guard import get_memory_stats, reclaim_memory
    from app.services.watermark_guard import is_ocr_loaded

    with TestClient(app) as client:
        h = client.get("/api/health")
        assert h.status_code == 200
        body = h.json()
        assert body["status"] == "ok"
        assert "memory_mb" in body
        assert "peak_memory_mb" in body
        assert "low_memory_mode" in body
        assert "ocr_loaded" in body

        gc_resp = client.post("/api/health/gc")
        assert gc_resp.status_code == 200
        gc_body = gc_resp.json()
        assert gc_body["reclaimed"] is True
        assert gc_body["ocr_loaded"] is False
        assert is_ocr_loaded() is False

    stats = reclaim_memory("test_check", release_ocr=True)
    assert isinstance(stats["rss_mb"], float)
    assert get_memory_stats()["ocr_loaded"] is False


def test_zero_ai_deity_policy_and_google_bing_playwright_controller(tmp_path):
    from PIL import Image as PilImage, ImageDraw as PilDraw
    from app.routers import generate as gen_router
    from app.routers.batch import ReferenceDownloadRequest
    from app.services.compliance import (
        is_ai_generated_provider,
        validate_auto_approval,
        validate_facebook_compliance,
    )
    from app.services.free_sources_downloader import (
        DEFAULT_BING_QUERY,
        DEFAULT_GOOGLE_QUERY,
        DEFAULT_SOURCES,
        infer_exact_deity_from_candidate,
        is_free_unwatermarked_url,
        validate_candidate_deity_match,
    )

    # 1. Default Playwright search keywords & sources
    assert DEFAULT_GOOGLE_QUERY == "Hindu Deities"
    assert DEFAULT_BING_QUERY == "Hindu Deities 4K"
    assert DEFAULT_SOURCES == ["google_images", "bing_images"]

    dl_req = ReferenceDownloadRequest()
    assert dl_req.google_query == "Hindu Deities"
    assert dl_req.bing_query == "Hindu Deities 4K"
    assert dl_req.sources == ["google_images", "bing_images"]

    # 2. Zero AI providers in default generate router
    provider_names = [p.name for p in gen_router.PROVIDERS]
    assert provider_names == ["curated_library"]
    assert all(not is_ai_generated_provider(name) for name in provider_names)

    # 3. AI providers strictly rejected by compliance & 10-point Auto-Approval
    for ai_prov in ("pollinations", "huggingface", "stable_horde", "local_sd", "pollinations_ref_guided", "ai_traditional"):
        assert is_ai_generated_provider(ai_prov) is True
        comp = validate_facebook_compliance(
            caption="Om Namah Shivaya! May Lord Shiva bless your family with peace and strength.",
            hashtags=["#LordShiva", "#Mahadev", "#OmNamahShivaya", "#Devotional", "#Bhakti", "#SanatanaDharma"],
            image_width=1080,
            image_height=1350,
            deity_name="Lord Shiva",
            provider=ai_prov,
            allow_auto_schedule=True,
        )
        assert comp.compliant is False
        assert any("ai-generated" in v.lower() for v in comp.violations)

    clean_fp = tmp_path / "authentic_shiva.jpg"
    im = PilImage.new("RGB", (800, 1000), (22, 48, 118))
    d = PilDraw.Draw(im)
    d.ellipse([160, 140, 640, 620], fill=(235, 185, 50), outline=(190, 45, 40), width=14)
    d.polygon([(400, 220), (570, 760), (230, 760)], fill=(195, 45, 55))
    im.save(clean_fp, format="JPEG", quality=94)

    ai_auto = validate_auto_approval(
        image_path=clean_fp,
        caption="Om Namah Shivaya! May Lord Shiva bless your family with serene devotion and inner peace.",
        hashtags=[
            "#LordShiva", "#Mahadev", "#OmNamahShivaya", "#HarHarMahadev", "#Bholenath", "#ShivaBhakti",
            "#SanatanaDharma", "#HinduDevotional", "#DivineGrace", "#ShivaTemple", "#ShivShakti", "#Bhakti",
        ],
        deity_name="Lord Shiva",
        already_posted=False,
        is_duplicate_recent=False,
        provider="pollinations",
        allow_auto_schedule=True,
        skip_ocr_for_offline_test=True,
    )
    assert ai_auto.approved is False
    assert "matches_hindu_devotional_standards" in ai_auto.failed_checks
    assert "respectful_deity_representation" in ai_auto.failed_checks

    # 4. AI-art search results strictly blocked in URLs & titles
    assert is_free_unwatermarked_url("https://th.bing.com/th/id/OIG2.abc12345", "bing_images") is False
    assert is_free_unwatermarked_url("https://cdn.midjourney.com/shiva.jpg", "google_images") is False
    assert is_free_unwatermarked_url("https://example.org/ai-generated-lord-shiva.jpg", "bing_images") is False
    ok_ai_title, rsn_ai = validate_candidate_deity_match("shiva", "Lord Shiva AI Generated Midjourney Wallpaper 4K")
    assert ok_ai_title is False
    assert "ai_generated" in rsn_ai

    # 5. Broad hub keyword results ('Hindu Deities' / 'Hindu Deities 4K') map cleanly to exact deities
    matched = infer_exact_deity_from_candidate(
        "Lord Ganesha Temple Idol Darshan 4K Wallpaper",
        "https://example.org/hindu-deities/ganesha-darshan",
        "https://example.org/img/ganesha_4k.jpg",
    )
    assert matched == ("Ganesha", "ganesha")
    assert infer_exact_deity_from_candidate(
        "Lord Krishna AI Generated Midjourney Art 4K",
        "https://example.org/ai-art/krishna",
        "https://example.org/img/krishna_ai.jpg",
    ) is None


def test_anti_human_portrait_deity_validation_and_post_deletion(tmp_path):
    from PIL import Image as PilImage, ImageDraw as PilDraw
    from app.services.deity_visual_guard import detect_non_deity_human_portrait
    from app.services.free_sources_downloader import (
        is_free_unwatermarked_url,
        validate_candidate_deity_match,
    )

    # 1. Ordinary people, politicians, actors, personal surnames & bare human names MUST be rejected
    bad_titles = [
        ("venkateswara", "Venkateswara Rao MLA Biography", "https://example.org/bio", "https://example.org/v.jpg"),
        ("venkateswara", "Dr. Balaji Reddy Press Meet", "https://example.org/news", "https://example.org/b.jpg"),
        ("venkateswara", "Venkateswara", "https://example.org/profile/123", "https://example.org/v2.jpg"),
        ("krishna", "Krishna Kumar CEO Interview", "https://example.org/ceo", "https://example.org/k.jpg"),
        ("rama", "Rama Naidu Tollywood Producer", "https://example.org/movie", "https://example.org/r.jpg"),
        ("lakshmi", "Lakshmi Sharma Actress Red Carpet", "https://example.org/actress", "https://example.org/l.jpg"),
        ("surya", "Surya Actor Tamil Movie Hero", "https://example.org/cinema", "https://example.org/s.jpg"),
    ]
    for did, title, purl, iurl in bad_titles:
        ok, reason = validate_candidate_deity_match(did, title, purl, iurl)
        assert ok is False, f"Human portrait title unexpectedly accepted for {did}: {title!r} ({reason})"

    # 2. News / celebrity / politician / social profile domains MUST be blocked
    for bad_url in (
        "https://media.licdn.com/dms/image/venkateswara.jpg",
        "https://pbs.twimg.com/profile_images/balaji.jpg",
        "https://www.sakshi.com/sites/default/files/venkateswara-rao.jpg",
        "https://static.toiimg.com/timesofindia/balaji.jpg",
        "https://www.myneta.info/images_candidate/venkateswara.jpg",
        "https://www.kirtanarts.com/cdn/shop/files/venkateswara.jpg",
    ):
        assert is_free_unwatermarked_url(bad_url, "bing_images") is False

    # 3. Genuine Hindu deity titles (including Raja Ravi Varma paintings!) MUST still pass
    good_titles = [
        ("venkateswara", "Lord Sri Venkateswara Swamy Tirumala Temple Idol Darshan 4K"),
        ("lakshmi", "Goddess Maha Lakshmi Raja Ravi Varma Traditional Painting HD"),
        ("shiva", "Lord Shiva Mahadev Temple Murti Darshan 4K"),
    ]
    for did, title in good_titles:
        ok, reason = validate_candidate_deity_match(did, title, "https://example.org/deities", "https://example.org/art.jpg")
        assert ok is True, f"Valid deity title rejected ({reason}): {title}"

    # 4. Visual Human-Portrait Guard MUST reject a smooth studio white-shirt headshot
    headshot = PilImage.new("RGB", (540, 675), (96, 52, 22))  # Warm brown studio backdrop
    hd = PilDraw.Draw(headshot)
    hd.ellipse([135, 115, 405, 425], fill=(215, 148, 108))  # Smooth natural human face
    hd.arc([150, 95, 390, 240], start=180, end=360, fill=(22, 18, 16), width=35)  # Dark hair cap
    hd.rectangle([50, 465, 490, 675], fill=(242, 240, 238))  # Modern white collared shirt
    hs_fp = tmp_path / "human_headshot.jpg"
    headshot.save(hs_fp, format="JPEG", quality=92)
    vis_ok, vis_reason, _ = detect_non_deity_human_portrait(hs_fp, deity_id="venkateswara")
    assert vis_ok is False, f"Synthetic studio human headshot was not rejected: {vis_reason}"
    assert "human" in vis_reason.lower()

    # 5. DELETE /api/facebook/posts/{post_id} marks post deleted while preserving posted_images blacklist
    with TestClient(app) as client:
        missing = client.delete("/api/facebook/posts/999999")
        assert missing.status_code == 404

        # 6. Stage 2 -> Stage 3 direct approval endpoint validates & schedules an authentic reference image
        pages = client.get("/api/facebook/pages").json()
        refs = client.get("/api/batch/references").json()
        assert refs["total"] >= 1
        pick = next((it for it in refs["items"] if it["deity_id"] in ("ganesha", "lakshmi", "vishnu", "shiva", "hanuman")), refs["items"][0])
        app_ref = client.post(
            "/api/batch/references/approve-item",
            json={
                "rel_path": pick["rel_path"],
                "source": pick["source"],
                "deity_id": pick["deity_id"],
                "page_id": pages[0]["id"],
                "language": "Telugu",
                "size": "1080x1350",
            },
        )
        assert app_ref.status_code == 200, app_ref.text
        assert app_ref.json()["status"] == "scheduled"











