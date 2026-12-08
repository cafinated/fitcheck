"""Pexels via its official, free API (https://www.pexels.com/api/). Key: PEXELS_API_KEY.

A source's handle is a search query, e.g. "men street style". Pexels photos are free to download and use
(https://www.pexels.com/license/); each saved post links back to the photo's Pexels page and credits the photographer.
"""
from __future__ import annotations

import os
import time

import requests

from .common import ScrapedMedia, ScrapedPost, fetch_image, log

API = "https://api.pexels.com/v1/search"


class NoCredentials(RuntimeError):
    pass


class Client:
    def __init__(self) -> None:
        self.key = os.environ.get("PEXELS_API_KEY", "").strip()
        if not self.key:
            raise NoCredentials("PEXELS_API_KEY is not set")
        self.s = requests.Session()
        self.s.headers.update({"Authorization": self.key, "User-Agent": "fitcheck/1.0"})

    def check(self) -> None:
        r = self.s.get(API, params={"query": "menswear", "per_page": 1}, timeout=30)
        if r.status_code in (401, 403):
            raise NoCredentials(f"Pexels refused the key ({r.status_code})")
        r.raise_for_status()

    def search(self, query: str, page: int) -> dict:
        for attempt in range(3):
            r = self.s.get(API, params={"query": query, "per_page": 80, "page": page, "orientation": "portrait"},
                           timeout=30)
            if r.status_code == 429:
                log.warning("Pexels hourly limit reached; stopping until the next run")
                return {"photos": []}
            if r.status_code >= 500:
                time.sleep(10 * (attempt + 1))
                continue
            r.raise_for_status()
            left = r.headers.get("X-Ratelimit-Remaining")
            if left is not None and int(left) < 20:
                log.warning("Pexels monthly budget nearly used (%s left)", left)
                return {"photos": r.json().get("photos", []), "next_page": None}
            return r.json()
        return {"photos": []}


def iter_posts(api: Client, query: str, limit: int, known: set[str], cfg: dict):
    """Yield up to `limit` new photos for a search, best matches first. Goes deeper on later runs."""
    yielded = 0
    for page in range(1, int(cfg.get("max_pages", 10)) + 1):
        data = api.search(query, page)
        photos = data.get("photos") or []
        for p in photos:
            if yielded >= limit:
                return
            pid = f"pexels_{p['id']}"
            if pid in known:
                continue
            src = (p.get("src") or {}).get("large2x") or (p.get("src") or {}).get("original")
            try:
                img = fetch_image(src)
            except Exception as e:  # noqa: BLE001
                log.info("  pexels %s unreadable: %s", p["id"], e)
                continue
            alt = (p.get("alt") or "").strip()
            yielded += 1
            yield ScrapedPost(
                platform_post_id=pid, url=p.get("url"),
                caption=" · ".join(filter(None, [alt, f"Photo by {p.get('photographer')} on Pexels"])),
                hashtags=[], posted_at=None, like_count=None, is_video=False,
                media=[ScrapedMedia(image=img)],
            )
        if not photos or not data.get("next_page"):
            return
