"""Backup route: read a public Instagram viewer site with a headless browser.

Used only when the burner account is blocked. Viewer sites change domains and
markup often, so the URL template and filters live in the `settings` table
(key 'viewer') and can be changed without a code change:
  {"url": "https://imginn.com/{handle}/", "scrolls": 15,
   "media_hosts": ["cdninstagram", "fbcdn", "imginn"], "min_px": 400}
This route gets images and videos but no captions or dates.
"""
from __future__ import annotations

import hashlib
import io
import re

import requests
from PIL import Image
from playwright.sync_api import sync_playwright

from .common import UA, ScrapedMedia, ScrapedPost, log
from .frames import pick_frames

DEFAULT = {"url": "https://imginn.com/{handle}/", "scrolls": 15,
           "media_hosts": ["cdninstagram", "fbcdn", "imginn"], "min_px": 400}


def iter_posts(handle: str, limit: int, known: set[str], cfg: dict | None = None):
    cfg = {**DEFAULT, **(cfg or {})}
    url = cfg["url"].format(handle=handle)
    found: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(user_agent=UA, viewport={"width": 1280, "height": 2000})
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)
        for _ in range(int(cfg["scrolls"])):
            urls = page.eval_on_selector_all(
                "img, video, source, a[href]",
                "els => els.map(e => e.currentSrc || e.src || e.href || e.getAttribute('data-src')).filter(Boolean)")
            for u in urls:
                if u not in found and any(h in u for h in cfg["media_hosts"]) and not re.search(r"(s150x150|profile_pic|/avatar)", u):
                    found.append(u)
            if len(found) >= limit * 2:
                break
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(2500)
            more = page.query_selector("text=/load more/i")
            if more:
                more.click()
                page.wait_for_timeout(2500)
        browser.close()
    log.info("Viewer page listed %d media links for @%s", len(found), handle)

    yielded = 0
    for u in found:
        if yielded >= limit:
            break
        pid = "v_" + hashlib.sha1(re.sub(r"\?.*$", "", u).encode()).hexdigest()[:20]
        if pid in known:
            continue
        try:
            if re.search(r"\.mp4($|\?)", u):
                media = pick_frames(u)
                is_video = True
            else:
                r = requests.get(u, headers={"User-Agent": UA}, timeout=60)
                r.raise_for_status()
                img = Image.open(io.BytesIO(r.content))
                if min(img.size) < cfg["min_px"]:
                    continue
                media, is_video = [ScrapedMedia(image=img)], False
        except Exception as e:  # noqa: BLE001
            log.warning("Viewer media failed %s: %s", u[:80], e)
            continue
        if media:
            yielded += 1
            yield ScrapedPost(platform_post_id=pid, url=url, caption=None, hashtags=[],
                              posted_at=None, like_count=None, is_video=is_video, media=media)
