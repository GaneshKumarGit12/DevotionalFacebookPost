from __future__ import annotations

"""
Playwright + Microsoft Edge Persistent Session Facebook Page Publisher.
Provides reliable devotional image + Unicode caption publishing to any
configured Facebook Page, WITH live post-submission feed verification & proof capture.
"""

import asyncio
import logging
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Callable

from app.config import SCREENSHOTS_DIR, settings

logger = logging.getLogger(__name__)

try:
    from playwright.async_api import async_playwright, BrowserContext, Page
except ImportError:
    async_playwright = None  # type: ignore
    BrowserContext = Any  # type: ignore
    Page = Any  # type: ignore


STEALTH_SCRIPT = """
(() => {
    try { Object.defineProperty(navigator, 'webdriver', { get: () => undefined, configurable: true }); } catch (_) {}
    try {
        if (!window.chrome) window.chrome = {};
        if (!window.chrome.runtime) {
            window.chrome.runtime = { id: 'aapbdbdomjkkjkaonfhkkikfgjllcleb', connect: () => {}, sendMessage: () => {} };
        }
    } catch (_) {}
})();
"""


def kill_stale_session_processes(data_dir: Path) -> None:
    """Terminates any orphaned Edge/Chromium holding a lock on this automation profile (Windows)."""
    if sys.platform != "win32":
        return
    try:
        folder_token = re.sub(r"[^A-Za-z0-9_.-]", "", data_dir.name)
        if len(folder_token) < 4:
            return
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {{ ($_.Name -match 'msedge|chrome|chromium') -and ($_.CommandLine -like '*{folder_token}*') }} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}",
            ],
            capture_output=True,
            timeout=5,
        )
    except Exception:
        pass


def clean_stale_lockfiles(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"):
        fpath = data_dir / fname
        if fpath.exists():
            try:
                if fpath.is_dir():
                    shutil.rmtree(fpath, ignore_errors=True)
                else:
                    fpath.unlink(missing_ok=True)
            except Exception:
                pass


def is_session_dir_ready(session_dir: str | Path | None) -> bool:
    p = Path(session_dir) if session_dir else settings.resolve_fb_session_dir()
    if not p.exists():
        return False
    return (p / "Local State").exists() or (p / "Default").exists()


def launch_edge_for_manual_login(
    session_dir: str | None = None,
    url: str = "https://www.facebook.com/",
) -> dict[str, Any]:
    safe_url = url.strip() if url else "https://www.facebook.com/"
    if not re.match(r"^https://(www\.|m\.|business\.)?facebook\.com(/|$)", safe_url, flags=re.IGNORECASE):
        safe_url = "https://www.facebook.com/"
    target_dir = Path(session_dir) if session_dir else settings.resolve_fb_session_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    kill_stale_session_processes(target_dir)
    clean_stale_lockfiles(target_dir)

    edge_candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    exe = next((c for c in edge_candidates if os.path.exists(c)), "msedge.exe")
    subprocess.Popen(
        [
            exe,
            "--new-window",
            f"--user-data-dir={str(target_dir)}",
            "--no-first-run",
            "--no-default-browser-check",
            safe_url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {
        "launched": True,
        "executable": exe,
        "session_dir": str(target_dir),
        "message": "Microsoft Edge opened with your Facebook session profile. Sign in if needed, then close Edge before posting.",
    }


async def _ensure_facebook_logged_in(page: Page) -> None:
    """
    Checks if Facebook is authenticated; if redirected to login, securely signs in
    using private credentials loaded from .env (SecretStr — never logged or exposed).
    If Facebook presents a 2FA/checkpoint challenge, prompts the user to approve in Edge.
    """
    url_low = (page.url or "").lower()
    email_input = page.locator('input[name="email"]').first
    needs_login = "login" in url_low or (await email_input.count() > 0 and await email_input.is_visible())
    if not needs_login:
        return

    username = (
        settings.facebook_username.get_secret_value().strip()
        or settings.facebook_account.get_secret_value().strip()
    )
    password = settings.facebook_password.get_secret_value().strip()
    if not username or not password:
        raise RuntimeError(
            "Facebook session is not logged in and no credentials are configured in .env. "
            "Click 'Open Facebook in Edge' in Settings to sign in once."
        )

    logger.info("Facebook login required; authenticating silently via configured .env session...")
    await email_input.fill(username)
    pass_input = page.locator('input[name="pass"]').first
    await pass_input.wait_for(state="visible", timeout=8000)
    await pass_input.fill(password)

    login_btn = page.locator('button[name="login"], button[type="submit"], div[role="button"]:has-text("Log in")').first
    if await login_btn.count() > 0:
        await login_btn.click()
    else:
        await page.keyboard.press("Enter")

    await asyncio.sleep(5.0)
    post_url = (page.url or "").lower()
    if any(k in post_url for k in ("two_step_verification", "checkpoint", "login")):
        raise RuntimeError(
            "Facebook requested manual verification (2FA / security checkpoint). "
            "Please complete login in Edge via 'Open Facebook in Edge' in Settings, close Edge, and retry."
        )


async def _ensure_page_profile(page: Page, page_url: str, page_name: str) -> bool:
    name_variants = [page_name]
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", page_name).strip()
    if spaced not in name_variants:
        name_variants.append(spaced)
    unspaced = page_name.replace(" ", "").strip()
    if unspaced not in name_variants:
        name_variants.append(unspaced)

    m = re.search(r"id=(\d+)", page_url or "")
    target_id = m.group(1) if m else ""

    try:
        curr_url = page.url or ""
        if (target_id and target_id not in curr_url) and (page_url and page_url not in curr_url):
            await page.goto(page_url, wait_until="domcontentloaded", timeout=45000)
            await asyncio.sleep(3)

        try:
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.4)
        except Exception:
            pass

        # 1. Direct "Switch" trigger banner on Page
        switch_clicked = False
        direct_btn = page.locator(
            'div[role="navigation"] div[role="button"]:has-text("Switch"), '
            'div[aria-label="Switch"][role="button"], '
            'div[role="button"]:has-text("Switch Now"), '
            'div[aria-label*="Switch into" i], '
            'div[aria-label*="Switch to" i]'
        ).first
        if await direct_btn.count() > 0 and await direct_btn.is_visible():
            try:
                await direct_btn.click(timeout=5000)
                switch_clicked = True
            except Exception:
                pass
            if switch_clicked:
                await asyncio.sleep(2.5)
                confirm_btn = page.locator(
                    'div[role="dialog"] div[role="button"]:has-text("Switch"), '
                    'div[role="dialog"] button:has-text("Switch")'
                ).first
                if await confirm_btn.count() > 0 and await confirm_btn.is_visible():
                    await confirm_btn.click(timeout=5000)
                await asyncio.sleep(6)

        # 2. If composer still not visible, switch via top-right profile menu (+ See all profiles fallback)
        has_composer = await page.evaluate(
            """() => {
                const body = document.body.innerText || '';
                return body.includes("What's on your mind") || body.includes("Create a post") || body.includes("Create post") || body.includes("Write something");
            }"""
        )
        if not has_composer:
            profile_btn = page.locator(
                'div[aria-label="Your profile"], div[aria-label="Your Profile"], [aria-label="Your profile"][role="button"]'
            ).first
            if await profile_btn.count() > 0 and await profile_btn.is_visible():
                await profile_btn.click(timeout=5000)
                await asyncio.sleep(2)
                switched = False
                for variant in name_variants:
                    tile = page.locator(
                        f'div[role="dialog"] div[role="button"]:has-text("{variant}"), '
                        f'div[role="menu"] div[role="button"]:has-text("{variant}")'
                    ).first
                    if await tile.count() > 0 and await tile.is_visible():
                        await tile.click(timeout=5000)
                        switched = True
                        await asyncio.sleep(6)
                        break

                if not switched:
                    see_all = page.locator(
                        'div[role="button"]:has-text("See all profiles"), span:has-text("See all profiles")'
                    ).first
                    if await see_all.count() > 0 and await see_all.is_visible():
                        await see_all.click(timeout=4000)
                        await asyncio.sleep(2)
                        for variant in name_variants:
                            tile2 = page.locator(
                                f'div[role="dialog"] div[role="button"]:has-text("{variant}"), '
                                f'div[role="menu"] div[role="button"]:has-text("{variant}")'
                            ).first
                            if await tile2.count() > 0 and await tile2.is_visible():
                                await tile2.click(timeout=5000)
                                await asyncio.sleep(6)
                                break

        curr_url = page.url or ""
        if page_url and (target_id and target_id not in curr_url):
            await page.goto(page_url, wait_until="domcontentloaded", timeout=45000)
            await asyncio.sleep(3)
        return True
    except Exception as exc:
        logger.warning("Facebook profile switch warning for %s: %s", page_name, exc)
        return False


def classify_composer_submit_status(
    page_text: str,
    dialog_texts: list[str],
    online: bool = True,
    has_posting_overlay: bool = False,
) -> dict[str, Any]:
    """
    Pure classifier for Facebook's post-click composer state.
    Detects:
      - Offline toasts ('You are currently offline. Refresh') or navigator.onLine=False
      - Explicit Facebook post-submit error banners ('Couldn't post', 'Unable to post', etc.)
      - Active 'Posting' spinner overlays (inside OR outside div[role='dialog'])
      - Whether the composer dialog is still open
    """
    body_low = (page_text or "").lower()
    visible_dialogs = [d for d in (dialog_texts or []) if d]
    dialogs_low = [d.lower() for d in visible_dialogs]

    offline_phrases = (
        "you are currently offline",
        "you're offline",
        "no internet connection",
        "check your internet connection",
    )
    offline_match = next((p for p in offline_phrases if p in body_low), "")
    is_offline = (not online) or bool(offline_match)

    error_phrases = (
        "couldn't post",
        "unable to post",
        "failed to post",
        "post couldn't be shared",
        "your post couldn't be shared",
        "something went wrong. please try again",
    )
    error_match = next((p for p in error_phrases if p in body_low), "")
    has_submit_error = bool(error_match)

    posting_in_dialog = any(re.search(r"\bposting\b", d, re.IGNORECASE) for d in visible_dialogs)
    posting_standalone = bool(re.search(r"(?m)^\s*posting\s*$", page_text or "", re.IGNORECASE))
    is_submitting = bool(has_posting_overlay or posting_in_dialog or posting_standalone)

    composer_markers = (
        "create post",
        "post settings",
        "posting",
        "hosting an event",
        "promote your event",
    )
    composer_open = bool(
        has_posting_overlay
        or any(any(marker in dl for marker in composer_markers) for dl in dialogs_low)
    )

    reason = ""
    if is_offline:
        reason = f"Facebook offline ({offline_match or 'navigator.onLine=false'})"
    elif has_submit_error:
        reason = f"Facebook submit error ({error_match})"
    elif is_submitting:
        reason = "Posting in progress"
    elif composer_open:
        reason = "Composer still open"
    else:
        reason = "Composer closed"

    return {
        "is_offline": is_offline,
        "has_submit_error": has_submit_error,
        "is_submitting": is_submitting,
        "composer_open": composer_open,
        "reason": reason,
    }


async def _verify_post_visible_on_page(
    page: Page,
    page_url: str,
    caption: str,
) -> tuple[bool, str]:
    """
    Reloads the Facebook Page and reviews the live feed DOM to verify that the
    newly submitted devotional post actually appeared on the Page.
    """
    # Extract distinct probe tokens from the caption & hashtags
    hashtags = re.findall(r"#[A-Za-z0-9_]+", caption)
    non_empty_lines = [ln.strip() for ln in caption.splitlines() if len(ln.strip()) >= 8]
    probe_tokens: list[str] = []
    if non_empty_lines:
        # First meaningful greeting line (first 24 chars)
        probe_tokens.append(non_empty_lines[0][:24])
    for ln in non_empty_lines:
        if "mantra" in ln.lower() or "ॐ" in ln:
            probe_tokens.append(ln[:24])
            break
    probe_tokens.extend(hashtags[:3])

    try:
        await page.goto(page_url, wait_until="domcontentloaded", timeout=45000)
        await asyncio.sleep(5.0)

        # Facebook Page "All" tab places Details, Photos, Composer, Featured, and Meta promo card
        # above the Posts list (~2200-2700px). Scroll past "List view" so top posts load cleanly.
        for y in (1200, 2100, 2650):
            await page.evaluate(f"window.scrollTo(0, {y})")
            await asyncio.sleep(1.8)

        check = await page.evaluate(
            """(probes) => {
                const fullText = document.body.innerText || '';
                const listIdx = fullText.indexOf('List view');
                const feedText = listIdx !== -1 ? fullText.slice(listIdx, listIdx + 4000) : fullText.slice(0, 4000);
                const cleanFeed = feedText.replace(/[\\u034f\\u200b-\\u200f\\u202a-\\u202e\\ufeff]/g, '');
                const matched = probes.filter(p => p && cleanFeed.toLowerCase().includes(p.toLowerCase()));
                const hasJustNow = /\\b(just now|1m|2m|3m|1 min|few seconds)\\b/i.test(cleanFeed);

                // Find the 'List view' element Y position so we ONLY scroll to post cards BELOW it (never the Photos strip above!)
                const allSpans = Array.from(document.querySelectorAll('span, div'));
                const listEl = allSpans.find(el => (el.innerText || '').trim() === 'List view');
                const listY = listEl ? (listEl.getBoundingClientRect().top + window.scrollY) : 1900;

                const postImgs = Array.from(document.querySelectorAll('img[src*="scontent"], img[src*="fbcdn"]'))
                    .filter(im => {
                        const r = im.getBoundingClientRect();
                        return r.width > 180 && r.height > 180 && (r.top + window.scrollY) > (listY + 80);
                    });
                if (postImgs.length > 0) {
                    postImgs[0].scrollIntoView({ block: 'center', behavior: 'instant' });
                } else {
                    window.scrollTo(0, listY + 420);
                }
                return { matched, hasJustNow, hasPostImage: postImgs.length > 0 };
            }""",
            probe_tokens,
        )
        await asyncio.sleep(1.5)

        matched = check.get("matched") or []
        has_just_now = bool(check.get("hasJustNow"))
        has_img = bool(check.get("hasPostImage"))

        if matched:
            detail = (
                f"Verified live on Page feed! Matched post content ({', '.join(matched[:2])})"
                + (" • marked 'Just now'" if has_just_now else "")
                + (" • photo confirmed" if has_img else "")
            )
            return True, detail

        if has_just_now and has_img:
            return True, "Verified live on Page feed ('Just now' post with uploaded photo detected)."

        return False, "Post submitted, but exact caption snippet was not yet visible in top feed (Facebook may still be processing the photo)."
    except Exception as exc:
        logger.warning("Post feed verification encountered warning: %s", exc)
        return False, f"Post submitted, feed verification check could not complete: {exc}"


async def publish_via_edge_browser(
    *,
    page_url: str,
    page_name: str,
    caption: str,
    image_path: Path,
    session_dir: str | None = None,
    on_step: Callable[[str, str, str], None] | None = None,
) -> dict[str, Any]:
    # On Windows, uvicorn --reload forces SelectorEventLoop, which does not support
    # asyncio subprocesses and raises bare NotImplementedError inside async_playwright().start().
    # Automatically offload to a dedicated ProactorEventLoop thread when needed.
    if sys.platform == "win32" and isinstance(asyncio.get_running_loop(), asyncio.SelectorEventLoop):
        def _run_in_proactor() -> dict[str, Any]:
            loop = asyncio.ProactorEventLoop()
            asyncio.set_event_loop(loop)
            try:
                return loop.run_until_complete(
                    _publish_via_edge_browser_impl(
                        page_url=page_url,
                        page_name=page_name,
                        caption=caption,
                        image_path=image_path,
                        session_dir=session_dir,
                        on_step=on_step,
                    )
                )
            finally:
                try:
                    loop.run_until_complete(loop.shutdown_asyncgens())
                except Exception:
                    pass
                loop.close()

        return await asyncio.to_thread(_run_in_proactor)

    return await _publish_via_edge_browser_impl(
        page_url=page_url,
        page_name=page_name,
        caption=caption,
        image_path=image_path,
        session_dir=session_dir,
        on_step=on_step,
    )


async def _publish_via_edge_browser_impl(
    *,
    page_url: str,
    page_name: str,
    caption: str,
    image_path: Path,
    session_dir: str | None = None,
    on_step: Callable[[str, str, str], None] | None = None,
) -> dict[str, Any]:
    def _emit(step_key: str, status: str, detail: str) -> None:
        if on_step:
            try:
                on_step(step_key, status, detail)
            except Exception:
                pass

    if async_playwright is None:
        raise RuntimeError("Playwright is not installed. Run: pip install playwright && playwright install chromium")

    if not image_path.exists():
        raise FileNotFoundError(f"Generated image not found: {image_path}")

    _emit("open_browser", "active", f"Launching Microsoft Edge & opening {page_name}...")
    data_dir = Path(session_dir) if session_dir else settings.resolve_fb_session_dir()
    kill_stale_session_processes(data_dir)
    clean_stale_lockfiles(data_dir)

    pw = await async_playwright().start()
    ctx: BrowserContext | None = None
    is_headless_env = sys.platform != "win32" and not os.environ.get("DISPLAY")
    ctx_viewport = {"width": 1366, "height": 900} if is_headless_env else None
    try:
        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-infobars",
        ]
        if not is_headless_env:
            launch_args.insert(0, "--start-maximized")

        if sys.platform == "win32":
            try:
                ctx = await pw.chromium.launch_persistent_context(
                    user_data_dir=str(data_dir),
                    channel="msedge",
                    headless=False,
                    viewport=None,
                    slow_mo=65,
                    ignore_default_args=["--enable-automation"],
                    args=launch_args,
                )
            except Exception as edge_err:
                logger.warning("Edge launch failed (%s), falling back to bundled Chromium", edge_err)
                ctx = await pw.chromium.launch_persistent_context(
                    user_data_dir=str(data_dir / "chromium_fallback"),
                    headless=False,
                    viewport=None,
                    slow_mo=65,
                    ignore_default_args=["--enable-automation"],
                    args=launch_args,
                )
        else:
            ctx = await pw.chromium.launch_persistent_context(
                user_data_dir=str(data_dir / "chromium_linux"),
                headless=is_headless_env,
                viewport=ctx_viewport,
                slow_mo=50,
                ignore_default_args=["--enable-automation"],
                args=launch_args,
            )

        ctx.set_default_timeout(15000)
        ctx.set_default_navigation_timeout(60000)
        await ctx.add_init_script(STEALTH_SCRIPT)

        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        target_url = page_url or settings.fb_default_page_url
        await page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
        await asyncio.sleep(3)

        # Verify authentication (auto-sign-in silently from .env if session expired)
        await _ensure_facebook_logged_in(page)
        if target_url and target_url not in (page.url or ""):
            await page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
            await asyncio.sleep(3)

        await _ensure_page_profile(page, page_url=target_url, page_name=page_name)
        _emit("open_browser", "done", f"Connected to {page_name} Page profile in Edge")
        _emit("upload_compose", "active", "Opening Facebook composer, typing devotional caption & uploading image...")

        dialog_loc = page.locator(
            'div[role="dialog"]:has(div[role="textbox"][contenteditable="true"]), '
            'div[role="dialog"]:has-text("Create post")'
        ).first

        composer_opened = False
        for attempt in range(5):
            if await dialog_loc.count() > 0 and await dialog_loc.is_visible():
                composer_opened = True
                break
            clicked = await page.evaluate(
                """() => {
                    const els = Array.from(document.querySelectorAll('div[role="button"], span, div[tabindex="0"]'));
                    const el = els.find(e => {
                        if (e.offsetParent === null) return false;
                        const t = (e.innerText || '').trim();
                        return t.includes("What's on your mind") || t.includes("Create a post") || t.includes("Create post") || t.includes("Write something");
                    });
                    if (el) {
                        const btn = el.closest('div[role="button"]') || el;
                        btn.scrollIntoView({ block: 'center', behavior: 'instant' });
                        btn.click();
                        return true;
                    }
                    return false;
                }"""
            )
            if clicked:
                await asyncio.sleep(2.5)
                if await dialog_loc.count() > 0 and await dialog_loc.is_visible():
                    composer_opened = True
                    break
            await page.evaluate("window.scrollBy(0, 260)" if attempt > 0 else "window.scrollTo(0, 0)")
            await asyncio.sleep(1.8)

        if not composer_opened:
            raise RuntimeError(
                f"Could not open Facebook post composer on '{page_name}'. Make sure this account is an admin of {target_url}."
            )

        # Helper: inspect attached media previews strictly INSIDE the Create post dialog
        async def _inspect_composer_media() -> dict[str, Any]:
            return await dialog_loc.evaluate(
                """(d) => {
                    const uniqueBlobs = new Set();
                    const uniqueScontent = new Set();
                    let hasEditAll = false;
                    let removeBtnCount = 0;
                    if (!d || d.offsetParent === null) {
                        return {
                            blobCount: 0,
                            largeMediaCount: 0,
                            effectiveCount: 0,
                            hasEditAll: false,
                            removeBtnCount: 0,
                        };
                    }
                    const txt = (d.innerText || '');
                    if (/\\bEdit all\\b/i.test(txt)) hasEditAll = true;
                    const imgs = Array.from(d.querySelectorAll('img'));
                    for (const im of imgs) {
                        const src = (im.getAttribute('src') || '').trim();
                        if (!src) continue;
                        const r = im.getBoundingClientRect();
                        if (r.width < 70 || r.height < 70) continue;
                        const st = window.getComputedStyle(im);
                        // Ignore hidden or blurred decorative backdrop clones of the same uploaded photo
                        if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') < 0.5) continue;
                        if (src.startsWith('blob:')) {
                            uniqueBlobs.add(src);
                        } else if (src.includes('scontent') && r.width >= 140 && r.height >= 140) {
                            // Ignore circular avatars/badges (border-radius 50%)
                            if ((st.borderRadius || '').includes('50%')) continue;
                            uniqueScontent.add(src.split('?')[0]);
                        }
                    }
                    const rmBtns = Array.from(d.querySelectorAll('[aria-label*="Remove" i], [aria-label*="Delete" i]'))
                        .filter(el => el.offsetParent !== null && !/close/i.test(el.getAttribute('aria-label') || ''));
                    removeBtnCount = rmBtns.length;

                    const blobCount = uniqueBlobs.size;
                    const scontentCount = uniqueScontent.size;
                    // When fresh blob: upload preview(s) exist, count unique blob URLs strictly (never add unrelated scontent images!)
                    const effectiveCount = blobCount > 0 ? blobCount : scontentCount;
                    return {
                        blobCount,
                        largeMediaCount: scontentCount,
                        effectiveCount,
                        hasEditAll,
                        removeBtnCount,
                    };
                }"""
            )

        # Helper: clear any stale auto-saved draft photos from Facebook's composer before uploading
        async def _clear_all_composer_media() -> None:
            for _ in range(6):
                state = await _inspect_composer_media()
                if state["effectiveCount"] == 0 and not state["hasEditAll"] and state["removeBtnCount"] == 0:
                    return
                removed = await dialog_loc.evaluate(
                    """(d) => {
                        if (!d || d.offsetParent === null) return '';
                        const btns = Array.from(d.querySelectorAll('div[role="button"], button, span[role="button"]'));
                        // Prefer direct 'Remove' / 'Remove photo' / 'Remove all' buttons on media container
                        const rm = btns.find(b => {
                            if (b.offsetParent === null) return false;
                            const lbl = ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).toLowerCase().trim();
                            return (
                                lbl.includes('remove photo') ||
                                lbl.includes('remove all') ||
                                lbl.includes('remove post') ||
                                lbl.includes('remove media') ||
                                lbl === 'remove'
                            );
                        });
                        if (rm) { rm.click(); return 'removed'; }
                        // Fallback: click the top-right 'x' button INSIDE the media preview wrapper (NOT the dialog header Close)
                        const closeBtns = btns.filter(b => {
                            if (b.offsetParent === null) return false;
                            const aria = (b.getAttribute('aria-label') || '').toLowerCase();
                            return aria === 'close' || aria.includes('remove');
                        });
                        if (closeBtns.length >= 2) {
                            closeBtns[closeBtns.length - 1].click();
                            return 'closed_media';
                        }
                        return '';
                    }"""
                )
                if not removed:
                    break
                logger.info("Cleared pre-existing draft attachment from Facebook composer (%s)", removed)
                await asyncio.sleep(1.0)

        # Clear any leftover draft photos/text so every post starts 100% clean with strictly ONE image
        await _clear_all_composer_media()

        textbox = dialog_loc.locator('div[role="textbox"][contenteditable="true"]').first
        await textbox.wait_for(state="visible", timeout=8000)
        await textbox.click(force=True)
        await asyncio.sleep(0.3)
        # Clear any auto-saved draft caption text before inserting the new devotional caption
        await page.keyboard.press("Control+A")
        await page.keyboard.press("Backspace")
        await asyncio.sleep(0.25)

        # Preserve Telugu / Devanagari / emojis cleanly via insert_text + Shift+Enter
        lines = caption.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for idx, line in enumerate(lines):
            if line:
                await page.keyboard.insert_text(line)
            if idx < len(lines) - 1:
                await page.keyboard.press("Shift+Enter")
        # Append a trailing space (NEVER Backspace onto a #hashtag, which opens FB's hashtag
        # autocomplete dropdown on top of the Next/Post button!) and blur the textbox cleanly.
        await page.keyboard.press("Space")
        await asyncio.sleep(0.5)
        await page.evaluate(
            """() => {
                const tb = document.querySelector('div[role="dialog"] div[role="textbox"][contenteditable="true"]');
                if (tb) tb.blur();
                const hdr = document.querySelector('div[role="dialog"] h2, div[role="dialog"] span');
                if (hdr) hdr.click();
            }"""
        )
        await asyncio.sleep(0.8)

        # Attach strictly ONE unique devotional image (single file, called ONCE)
        photo_btn = dialog_loc.locator(
            'div[aria-label*="Photo/video" i], div[aria-label*="Photo" i], div[role="button"]:has-text("Photo/video"), div[role="button"]:has-text("Add photos/videos")'
        ).first
        file_input = dialog_loc.locator('input[type="file"][accept*="image"], input[type="file"]').first
        if await file_input.count() == 0 and await photo_btn.count() > 0 and await photo_btn.is_visible():
            await photo_btn.click()
            await asyncio.sleep(1.2)
            file_input = dialog_loc.locator('input[type="file"][accept*="image"], input[type="file"]').first
        if await file_input.count() == 0:
            file_input = page.locator('input[type="file"][accept*="image"]').last

        if await file_input.count() == 0:
            raise RuntimeError("Could not find photo upload input inside Facebook composer.")

        await file_input.set_input_files([str(image_path)])
        # Wait specifically for the single uploaded photo preview (blob: or Edit/Remove photo controls)
        media_state: dict[str, Any] = {"effectiveCount": 0, "hasEditAll": False, "blobCount": 0}
        for _ in range(15):
            media_state = await _inspect_composer_media()
            if media_state["effectiveCount"] >= 1 or media_state["removeBtnCount"] >= 1:
                break
            await asyncio.sleep(1.0)
        await asyncio.sleep(2.0)

        # STRICT SINGLE-IMAGE POST GUARD: verify composer has EXACTLY 1 image (never 2, 3, or 4 duplicates!)
        media_state = await _inspect_composer_media()
        if media_state["effectiveCount"] == 0 and media_state["removeBtnCount"] == 0:
            raise RuntimeError("Uploaded image preview did not appear in Facebook composer; aborting post.")

        if media_state["effectiveCount"] > 1 or media_state["hasEditAll"]:
            logger.warning(
                "Facebook composer showed multiple images (%s) — clearing & re-attaching strictly 1 image...",
                media_state,
            )
            await _clear_all_composer_media()
            await asyncio.sleep(1.0)
            file_input_retry = dialog_loc.locator('input[type="file"][accept*="image"], input[type="file"]').first
            if await file_input_retry.count() == 0 and await photo_btn.count() > 0 and await photo_btn.is_visible():
                await photo_btn.click()
                await asyncio.sleep(1.0)
                file_input_retry = dialog_loc.locator('input[type="file"][accept*="image"], input[type="file"]').first
            if await file_input_retry.count() > 0:
                await file_input_retry.set_input_files([str(image_path)])
                await asyncio.sleep(3.0)
            media_state = await _inspect_composer_media()
            if media_state["effectiveCount"] != 1 or media_state["hasEditAll"]:
                try:
                    await page.screenshot(path=str(SCREENSHOTS_DIR / "fb_debug_multi_media.png"), full_page=False)
                except Exception:
                    pass
                raise RuntimeError(
                    f"Aborted Facebook post to prevent duplicate images inside one post "
                    f"(composer attached count={media_state['effectiveCount']}, blobs={media_state['blobCount']}, "
                    f"scontent={media_state['largeMediaCount']}, edit_all={media_state['hasEditAll']})."
                )

        # Save composer checkpoint screenshot so we know strictly 1 image + caption are attached
        try:
            await page.screenshot(path=str(SCREENSHOTS_DIR / "fb_composer_checkpoint.png"), full_page=False)
        except Exception:
            pass
        _emit("upload_compose", "done", "Verified strictly 1 unique artwork attached & caption + hashtags inserted")
        _emit("submit_post", "active", "Clicking Next/Post & handling any Facebook dialogs...")

        # Helper: click 'Next' inside 'Create post' dialog
        async def _click_next_in_composer() -> bool:
            next_loc = page.locator('div[role="dialog"] div[role="button"][aria-label="Next"]').last
            for attempt in range(15):
                if await next_loc.count() > 0 and await next_loc.is_visible():
                    dis = await next_loc.get_attribute("aria-disabled")
                    if dis != "true":
                        await next_loc.scroll_into_view_if_needed(timeout=3000)
                        await next_loc.click(timeout=5000)
                        logger.info("Clicked Facebook 'Next' button on attempt %s", attempt + 1)
                        return True
                direct_post = page.locator('div[role="dialog"] div[role="button"][aria-label="Post"]').last
                if await direct_post.count() > 0 and await direct_post.is_visible():
                    return True
                await asyncio.sleep(1.2)
            return False

        # Helper: detect whether real enabled 'Post' button is visible (vs frozen skeleton shimmer
        # or overlaid 'Promote your event' modal). Prefers the primary blue footer 'Post' button!
        async def _get_enabled_post_locator():
            best_idx = await page.evaluate(
                """() => {
                    const btns = Array.from(document.querySelectorAll('div[role="button"], button'));
                    // Clear any previous marker
                    for (const b of btns) b.removeAttribute('data-agy-post-btn');
                    let bestEl = null;
                    let bestScore = -1;
                    for (const b of btns) {
                        if (b.offsetParent === null) continue;
                        if (b.getAttribute('aria-disabled') === 'true' || b.disabled) continue;
                        // Never pick anything inside a 'Promote your event' popup
                        const dlg = b.closest('div[role="dialog"]');
                        if (dlg) {
                            const dtxt = (dlg.innerText || '').toLowerCase();
                            if ((dtxt.includes('promote your event') || dtxt.includes('create new event')) && !dtxt.includes('create post')) {
                                continue;
                            }
                        }
                        const aria = (b.getAttribute('aria-label') || '').trim();
                        const txt = (b.innerText || '').trim();
                        const isExactPost = /^post$/i.test(aria) || /^post$/i.test(txt);
                        if (!isExactPost) continue;
                        const r = b.getBoundingClientRect();
                        if (r.width < 40 || r.height < 24 || r.bottom < 0 || r.top > window.innerHeight) continue;
                        const bg = window.getComputedStyle(b).backgroundColor || '';
                        const m = bg.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)/);
                        const isBlue = m ? (parseInt(m[3], 10) > parseInt(m[1], 10) + 50 && parseInt(m[3], 10) > 150) : false;
                        const score = (isBlue ? 1000 : 0) + (r.width >= 100 ? 200 : 0) + Math.round(r.top);
                        if (score > bestScore) {
                            bestScore = score;
                            bestEl = b;
                        }
                    }
                    if (bestEl) {
                        bestEl.setAttribute('data-agy-post-btn', '1');
                        const r = bestEl.getBoundingClientRect();
                        return { found: true, x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), score: bestScore };
                    }
                    return { found: false };
                }"""
            )
            if best_idx and best_idx.get("found"):
                logger.info("Located Facebook Post button: %s", best_idx)
                return page.locator('[data-agy-post-btn="1"]').first
            return None

        # Helper: dismiss non-publishing FB intercept modals like 'Promote your event'
        # without ever touching the outer 'Create post' Close (X) button
        async def _dismiss_promote_event_modal() -> str:
            return await page.evaluate(
                """() => {
                    const dialogs = Array.from(document.querySelectorAll('div[role="dialog"]'));
                    for (const d of dialogs) {
                        if (d.offsetParent === null) continue;
                        const txt = (d.innerText || '').toLowerCase();
                        // Never touch the outer Create post / Post settings dialog itself
                        if (txt.includes('create post') || txt.includes('post settings') || txt.includes('uploaded media')) {
                            continue;
                        }
                        if (
                            txt.includes('promote your event') ||
                            txt.includes('tag your upcoming event') ||
                            txt.includes('create new event')
                        ) {
                            const closeBtn = d.querySelector('[aria-label="Close"], div[role="button"][aria-label*="Close" i], button[aria-label*="Close" i]');
                            if (closeBtn && closeBtn.offsetParent !== null) {
                                closeBtn.click();
                                return 'closed_promote_event';
                            }
                        }
                    }
                    return '';
                }"""
            )

        # Step A: Advance from 'Create post' to 'Post settings', with automatic Back -> Next
        # recovery if Facebook's 'Post settings' modal freezes on gray loading skeleton shimmer!
        await _click_next_in_composer()
        for recovery_try in range(3):
            found_post = False
            for _ in range(10):
                await asyncio.sleep(1.0)
                if await _get_enabled_post_locator() is not None:
                    found_post = True
                    break
            if found_post:
                break

            # Still stuck on 'Post settings' skeleton bars — recover by clicking Back (←) then Next
            back_btn = page.locator('div[role="dialog"] div[role="button"][aria-label="Back"]').last
            if recovery_try < 2 and await back_btn.count() > 0 and await back_btn.is_visible():
                msg = f"Facebook 'Post settings' stalled on loading skeleton — recovering via Back -> Next (retry {recovery_try + 1}/2)..."
                logger.warning(msg)
                _emit("submit_post", "active", msg)
                try:
                    await back_btn.click(timeout=4000)
                    await asyncio.sleep(2.2)
                    await _click_next_in_composer()
                except Exception as rec_err:
                    logger.warning("Post settings Back->Next recovery warning: %s", rec_err)
            else:
                break

        # Capture Step 2 screenshot once Post settings finished loading
        await asyncio.sleep(1.2)
        try:
            await page.screenshot(path=str(SCREENSHOTS_DIR / "fb_step2_post_settings.png"), full_page=False)
        except Exception:
            pass

        # Helper: inspect live composer/network state across dialogs AND global overlays/toasts
        async def _read_submit_state() -> dict[str, Any]:
            raw = await page.evaluate(
                """() => {
                    const dialogs = Array.from(document.querySelectorAll('div[role="dialog"]'))
                        .filter(d => d.offsetParent !== null)
                        .map(d => (d.innerText || '').slice(0, 1200));
                    const alerts = Array.from(document.querySelectorAll('[role="alert"], [role="status"], [aria-live]'))
                        .filter(el => el.offsetParent !== null)
                        .map(el => (el.innerText || '').trim())
                        .filter(Boolean);
                    const bodyText = (document.body && document.body.innerText ? document.body.innerText : '').slice(0, 3500);
                    const combinedText = alerts.length ? (alerts.join('\\n') + '\\n' + bodyText) : bodyText;
                    const hasPostingOverlay = Array.from(document.querySelectorAll('[role="progressbar"], div, span'))
                        .some(el => {
                            if (el.offsetParent === null) return false;
                            const t = (el.innerText || '').trim();
                            if (t !== 'Posting' && t !== 'Posting...') return false;
                            const r = el.getBoundingClientRect();
                            return r.width > 10 && r.height > 10 && r.top >= 0 && r.bottom <= window.innerHeight;
                        });
                    return {
                        online: navigator.onLine !== false,
                        pageText: combinedText,
                        dialogTexts: dialogs,
                        hasPostingOverlay,
                    };
                }"""
            )
            return classify_composer_submit_status(
                page_text=str(raw.get("pageText") or ""),
                dialog_texts=list(raw.get("dialogTexts") or []),
                online=bool(raw.get("online", True)),
                has_posting_overlay=bool(raw.get("hasPostingOverlay", False)),
            )

        # Step B: Click the real visible 'Post' button (NO force=True while animating) and confirm composer closes!
        # Never re-click 'Post' while Facebook is actively submitting ('Posting' spinner) to prevent duplicate posts.
        # Also detect 'You are currently offline' / network drops cleanly so we don't hang 64s on a frozen spinner.
        clicked_post = False
        need_reclick_after_modal = False
        composer_closed = False
        offline_detected = False
        submit_abort_reason = ""
        offline_hits = 0
        for attempt in range(8):
            # Dismiss any overlaid 'Promote your event' modal before clicking 'Post'
            dismissed_pre = await _dismiss_promote_event_modal()
            if dismissed_pre:
                logger.info("Dismissed blocking Facebook modal before Post click: %s", dismissed_pre)
                need_reclick_after_modal = True
                await asyncio.sleep(1.5)

            submit_state = await _read_submit_state()
            is_submitting = bool(submit_state["is_submitting"])
            if submit_state["is_offline"] and clicked_post:
                offline_hits += 1
                if offline_hits >= 4:
                    offline_detected = True
                    submit_abort_reason = submit_state["reason"]
                    break
            else:
                offline_hits = 0

            post_loc = None if (clicked_post and is_submitting) else await _get_enabled_post_locator()
            if post_loc is not None and (not clicked_post or need_reclick_after_modal or attempt in (2, 4, 6)):
                try:
                    await post_loc.scroll_into_view_if_needed(timeout=3000)
                    box = await post_loc.bounding_box()
                    if box and box["width"] > 20 and box["height"] > 15:
                        await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                    else:
                        await post_loc.click(timeout=5000)
                    clicked_post = True
                    need_reclick_after_modal = False
                    logger.info("Clicked Facebook 'Post' button (attempt %s, box=%s)", attempt + 1, box)
                except Exception as clk_err:
                    logger.warning("Playwright Post click warning: %s", clk_err)
            elif not clicked_post and attempt in (2, 5):
                # Extra skeleton recovery safety net inside submit loop
                back_btn = page.locator('div[role="dialog"] div[role="button"][aria-label="Back"]').last
                if await back_btn.count() > 0 and await back_btn.is_visible():
                    try:
                        await back_btn.click(timeout=4000)
                        await asyncio.sleep(2.0)
                        await _click_next_in_composer()
                        await asyncio.sleep(2.5)
                    except Exception:
                        pass

            # Wait up to 8s after each click to see if composer closes naturally
            for _ in range(5):
                await asyncio.sleep(1.6)
                # Handle Facebook post-intercept dialogs such as:
                # "Hosting an event? -> Publish Original Post", "Promote your event -> Close (X)",
                # "Publish anyway", or post-publish upsells ("Not now", "Boost", "WhatsApp", "Get messages")
                intercept_clicked = await page.evaluate(
                    """() => {
                        const dialogs = Array.from(document.querySelectorAll('div[role="dialog"]'));
                        for (const d of dialogs) {
                            if (d.offsetParent === null) continue;
                            const txt = (d.innerText || '').toLowerCase();
                            const btns = Array.from(d.querySelectorAll('div[role="button"], button, span[role="button"]'));

                            // 1. High-priority: "Hosting an event?" -> "Publish Original Post" / "Publish anyway"
                            const pubOrig = btns.find(b => {
                                const lbl = ((b.innerText || '') + ' ' + (b.getAttribute('aria-label') || '')).toLowerCase().trim();
                                return lbl.includes('publish original post') || lbl.includes('publish anyway') || lbl.includes('post anyway');
                            });
                            if (pubOrig) {
                                pubOrig.click();
                                return 'publish_original_post';
                            }

                            if (txt.includes('create post') || txt.includes('post settings') || txt.includes('posting') || txt.includes('uploaded media')) {
                                continue;
                            }

                            // 2. "Promote your event" / "Tag your upcoming event" modal -> close (X) ONLY this popup
                            if (txt.includes('promote your event') || txt.includes('tag your upcoming event') || txt.includes('create new event')) {
                                const closeBtn = d.querySelector('[aria-label="Close"], div[role="button"][aria-label*="Close" i], button[aria-label*="Close" i]');
                                if (closeBtn && closeBtn.offsetParent !== null) {
                                    closeBtn.click();
                                    return 'closed_promote_event';
                                }
                            }

                            // 3. Post-publish promotional upsells
                            if (txt.includes('not now') || txt.includes('whatsapp') || txt.includes('get messages') || txt.includes('add a button') || txt.includes('speak with people')) {
                                const btn = btns.find(b => {
                                    const lbl = ((b.innerText || '') + ' ' + (b.getAttribute('aria-label') || '')).toLowerCase().trim();
                                    return lbl === 'not now' || lbl === 'skip' || lbl === 'close';
                                });
                                if (btn) { btn.click(); return 'dismissed_upsell'; }
                            }
                        }
                        return '';
                    }"""
                )
                if intercept_clicked:
                    logger.info("Handled Facebook post-click modal: %s", intercept_clicked)
                    if intercept_clicked == "closed_promote_event":
                        need_reclick_after_modal = True
                        await asyncio.sleep(1.5)
                        break  # Break inner wait to immediately re-click 'Post' cleanly
                    await asyncio.sleep(2.5)

                poll_state = await _read_submit_state()
                if not poll_state["composer_open"]:
                    composer_closed = True
                    break

                if clicked_post and poll_state["is_offline"]:
                    offline_hits += 1
                    logger.warning(
                        "Facebook reported offline during post submit (poll %s/4): %s",
                        offline_hits,
                        poll_state["reason"],
                    )
                    if offline_hits >= 4:
                        offline_detected = True
                        submit_abort_reason = poll_state["reason"]
                        break
                else:
                    offline_hits = 0

                if clicked_post and poll_state["has_submit_error"]:
                    submit_abort_reason = poll_state["reason"]
                    break

            if composer_closed or offline_detected or submit_abort_reason:
                break

        verified_in_feed = False
        verification_note = ""
        if not clicked_post or not composer_closed:
            debug_file = SCREENSHOTS_DIR / "fb_debug_after_post_click.png"
            try:
                await page.screenshot(path=str(debug_file), full_page=False)
            except Exception:
                pass

            if offline_detected:
                raise RuntimeError(
                    f"ERR_INTERNET_DISCONNECTED: {submit_abort_reason} while submitting post "
                    f"(clicked_post={clicked_post}, closed={composer_closed}). Inspect {debug_file.name}."
                )

            # Deduplication safeguard: if Post WAS clicked while online and composer simply failed to close,
            # verify the live Page feed BEFORE raising an error so we NEVER double-post on automatic retry!
            if clicked_post and not submit_abort_reason:
                _emit("submit_post", "active", "Composer slow to close — checking live feed to prevent duplicate retry...")
                verified_in_feed, verification_note = await _verify_post_visible_on_page(
                    page=page,
                    page_url=target_url,
                    caption=caption,
                )
                if verified_in_feed:
                    composer_closed = True
                    verification_note = (
                        f"Composer stayed open after click, but live feed check confirmed post published "
                        f"(duplicate retry prevented): {verification_note}"
                    )
                    logger.info(verification_note)

            if not composer_closed:
                reason_suffix = f" [{submit_abort_reason}]" if submit_abort_reason else ""
                raise RuntimeError(
                    f"Facebook composer did not finish submitting (clicked_post={clicked_post}, closed={composer_closed})"
                    f"{reason_suffix}. Inspect {debug_file.name}."
                )

        _emit("submit_post", "done", "Facebook accepted & submitted the devotional post")
        if not verified_in_feed:
            _emit("verify_feed", "active", f"Reloading {page_name} feed, verifying live post & capturing proof...")
            await asyncio.sleep(4.0)

            # LIVE POST-SUBMISSION REVIEW: reload Page feed and confirm the post appeared!
            verified_in_feed, verification_note = await _verify_post_visible_on_page(
                page=page,
                page_url=target_url,
                caption=caption,
            )

        proof_name = f"fb_proof_{uuid.uuid4().hex[:10]}.png"
        proof_path = SCREENSHOTS_DIR / proof_name
        try:
            await page.screenshot(path=str(proof_path), full_page=False)
        except Exception:
            proof_name = ""

        _emit("verify_feed", "done", verification_note)
        return {
            "fb_post_id": f"edge_{uuid.uuid4().hex[:12]}",
            "proof_screenshot": proof_name,
            "verified_in_feed": verified_in_feed,
            "verification_note": verification_note,
        }
    finally:
        if ctx is not None:
            try:
                await ctx.close()
            except Exception:
                pass
        try:
            await pw.stop()
        except Exception:
            pass
