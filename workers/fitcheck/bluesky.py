"""Bluesky via its public AppView API (AT Protocol). No account or key needed.

A source's handle is a hashtag without the # (e.g. "menswear"), or a plain search with spaces. Only posts with attached photos are kept.
Posts labelled adult/graphic are skipped, and so are authors who asked not to be shown to logged-out viewers.
If Bluesky ever requires a login for search, set BSKY_HANDLE and BSKY_APP_PASSWORD (an app password, never
the real one) and the same code signs in.
"""
from __future__ import annotations

import os
import time
from datetime import datetime

import requests

from .common import ScrapedMedia, ScrapedPost, fetch_image, log

PUBLIC = "https://public.api.bsky.app/xrpc"
PDS = "https://bsky.social/xrpc"
SKIP_LABELS = {"porn", "sexual", "nudity", "graphic-media", "gore", "!hide", "!warn", "spam"}
MAX_IMAGES = 4


class NoCredentials(RuntimeError):
    pass


class Client:
    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "fitcheck/1.0 (personal outfit search)"
        self.base = PUBLIC
        self.last = 0.0

    def _login(self) -> None:
        who, pw = os.environ.get("BSKY_HANDLE", "").strip(), os.environ.get("BSKY_APP_PASSWORD", "").strip()
        if not who or not pw:
            raise NoCredentials("Bluesky search needs a login now: set BSKY_HANDLE and BSKY_APP_PASSWORD")
        r = self.s.post(f"{PDS}/com.atproto.server.createSession", json={"identifier": who, "password": pw}, timeout=30)
        r.raise_for_status()
        self.s.headers["Authorization"] = f"Bearer {r.json()['accessJwt']}"
        self.base = PDS

    def check(self) -> None:
        self.get("app.bsky.feed.searchPosts", q="#menswear", limit=1)

    def get(self, method: str, **params) -> dict:
        for attempt in range(4):
            wait = 1.0 - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            r = self.s.get(f"{self.base}/{method}", params=params, timeout=30)
            if r.status_code in (401, 403) and self.base == PUBLIC:
                log.info("Bluesky public search refused (%s); signing in", r.status_code)
                self._login()
                continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(15 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        r.raise_for_status()
        return r.json()


def _labels(obj: dict) -> set[str]:
    return {l.get("val", "") for l in (obj.get("labels") or [])}


def image_urls(post: dict) -> list[tuple[str, str]]:
    emb = post.get("embed") or {}
    if emb.get("$type") == "app.bsky.embed.recordWithMedia#view":
        emb = emb.get("media") or {}
    if emb.get("$type") != "app.bsky.embed.images#view":
        return []
    return [(i["fullsize"], i.get("alt") or "") for i in emb.get("images", []) if i.get("fullsize")][:MAX_IMAGES]


def skip_reason(post: dict, min_likes: int) -> str | None:
    if _labels(post) & SKIP_LABELS:
        return "adult/graphic label"
    author = post.get("author") or {}
    if "!no-unauthenticated" in _labels(author) or _labels(author) & SKIP_LABELS:
        return "author opted out"
    if (post.get("likeCount") or 0) < min_likes:
        return "few likes"
    if (post.get("record") or {}).get("reply"):
        return "reply"
    return None


def iter_posts(api: Client, handle: str, limit: int, known: set[str], cfg: dict):
    # A one-word handle is a hashtag ("menswear" -> "#menswear"); anything with a space is a plain search.
    query = handle if " " in handle or handle.startswith("#") else f"#{handle}"
    min_likes = int((cfg.get("min_likes_by_query") or {}).get(query, cfg.get("min_likes", 5)))
    yielded, cursor, looked = 0, None, 0
    skipped: dict[str, int] = {}
    while yielded < limit and looked < max(limit * 10, 300):
        params = {"q": query, "sort": cfg.get("sort", "top"), "limit": 100}
        if cfg.get("since_days"):
            params["since"] = datetime.utcfromtimestamp(time.time() - 86400 * int(cfg["since_days"])).strftime("%Y-%m-%dT%H:%M:%SZ")
        if cursor:
            params["cursor"] = cursor
        data = api.get("app.bsky.feed.searchPosts", **params)
        posts = data.get("posts") or []
        looked += len(posts)
        for p in posts:
            if yielded >= limit:
                break
            rkey = p["uri"].rsplit("/", 1)[-1]
            pid = f"bsky_{p['author']['did'].rsplit(':', 1)[-1]}_{rkey}"
            if pid in known:
                continue
            why = skip_reason(p, min_likes)
            urls = [] if why else image_urls(p)
            if not why and not urls:
                why = "no photo"
            if why:
                skipped[why] = skipped.get(why, 0) + 1
                continue
            media = []
            for u, _alt in urls:
                try:
                    img = fetch_image(u)
                    if min(img.size) >= 400:
                        media.append(ScrapedMedia(image=img))
                except Exception as e:  # noqa: BLE001
                    log.info("  bluesky image %s unreadable: %s", u, e)
            if not media:
                continue
            rec = p.get("record") or {}
            text = rec.get("text") or ""
            tags = [f.get("tag") for fc in rec.get("facets") or [] for f in fc.get("features") or []
                    if f.get("$type") == "app.bsky.richtext.facet#tag" and f.get("tag")]
            handle = p["author"].get("handle", "")
            try:
                posted = datetime.fromisoformat(rec["createdAt"].replace("Z", "+00:00"))
            except (KeyError, ValueError):
                posted = None
            yielded += 1
            yield ScrapedPost(
                platform_post_id=pid, url=f"https://bsky.app/profile/{handle}/post/{rkey}",
                caption=" · ".join(filter(None, [text, " ".join(a for _, a in urls if a), f"@{handle} on Bluesky"])),
                hashtags=tags, posted_at=posted, like_count=p.get("likeCount"), is_video=False, media=media,
            )
        cursor = data.get("cursor")
        if not cursor or not posts:
            break
    if skipped:
        log.info("  %s skipped: %s", query, ", ".join(f"{k} {v}" for k, v in sorted(skipped.items())))
