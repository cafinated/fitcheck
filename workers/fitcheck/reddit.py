"""Reddit subreddits via the official Data API (read-only, app-only OAuth).

Each subreddit is stored as an "influencer" with platform='reddit' and handle = the subreddit name, so its posts
go through the same save_post -> images -> tagger -> search flow as Instagram and Pinterest.

Only image posts are kept (single images and galleries). NSFW, spoiler, video, removed and link posts are skipped.
Needs REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET (a "script" app from reddit.com/prefs/apps).
"""
from __future__ import annotations

import html
import os
import re
import time
from datetime import datetime, timezone

import requests

from .common import ScrapedMedia, ScrapedPost, fetch_image, log

TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API = "https://oauth.reddit.com"
IMAGE_HOSTS = ("i.redd.it", "i.imgur.com")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
MAX_GALLERY = 6          # a big gallery is usually one outfit from many angles; the first few are enough
MIN_SIDE = 400           # skip tiny images (icons, screenshots of text)


class NoCredentials(RuntimeError):
    pass


def user_agent() -> str:
    # Reddit asks for <platform>:<app id>:<version> (by /u/<username>)
    who = os.environ.get("REDDIT_USERNAME", "").strip().strip("/").removeprefix("u/")
    return "github-actions:fitcheck:v1.0" + (f" (by /u/{who})" if who else "")


class Client:
    """Tiny app-only OAuth client that stays well under Reddit's 100 requests/minute."""

    def __init__(self) -> None:
        self.cid = os.environ.get("REDDIT_CLIENT_ID", "").strip()
        self.secret = os.environ.get("REDDIT_CLIENT_SECRET", "").strip()
        if not self.cid or not self.secret:
            raise NoCredentials("REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET are not set")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = user_agent()
        self.token: str | None = None
        self.token_until = 0.0
        self.last_call = 0.0

    def _auth(self) -> None:
        if self.token and time.time() < self.token_until - 60:
            return
        r = self.s.post(TOKEN_URL, auth=(self.cid, self.secret),
                        data={"grant_type": "client_credentials"}, timeout=30)
        if r.status_code in (401, 403):
            raise NoCredentials(f"Reddit refused the app credentials ({r.status_code}): {r.text[:200]}")
        r.raise_for_status()
        j = r.json()
        if "access_token" not in j:
            raise NoCredentials(f"Reddit gave no token: {j}")
        self.token, self.token_until = j["access_token"], time.time() + int(j.get("expires_in", 3600))

    def get(self, path: str, **params) -> dict:
        self._auth()
        params.setdefault("raw_json", 1)
        for attempt in range(4):
            wait = 1.0 - (time.time() - self.last_call)   # at most ~1 request a second
            if wait > 0:
                time.sleep(wait)
            self.last_call = time.time()
            r = self.s.get(f"{API}{path}", params=params, headers={"Authorization": f"bearer {self.token}"},
                           timeout=30)
            remaining = r.headers.get("x-ratelimit-remaining")
            if remaining is not None and float(remaining) < 5:
                reset = float(r.headers.get("x-ratelimit-reset", 60))
                log.info("Reddit rate budget nearly used, sleeping %.0fs", reset)
                time.sleep(reset + 1)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(10 * (attempt + 1))
                continue
            if r.status_code == 401:
                self.token = None
                self._auth()
                continue
            r.raise_for_status()
            return r.json()
        r.raise_for_status()
        return r.json()


def image_urls(d: dict) -> list[str]:
    """Direct image URLs for an image or gallery post, or [] if it isn't one."""
    if d.get("is_gallery") and d.get("media_metadata"):
        order = [it["media_id"] for it in (d.get("gallery_data") or {}).get("items", [])] or list(d["media_metadata"])
        out = []
        for mid in order:
            m = d["media_metadata"].get(mid) or {}
            if m.get("status") != "valid" or m.get("e") != "Image":
                continue
            src = (m.get("s") or {}).get("u")
            if src:
                out.append(html.unescape(src))
        return out[:MAX_GALLERY]
    url = html.unescape(d.get("url_overridden_by_dest") or d.get("url") or "")
    host = re.sub(r"^https?://", "", url).split("/")[0].lower()
    if host in IMAGE_HOSTS and url.lower().split("?")[0].endswith(IMAGE_EXT):
        return [url]
    if d.get("post_hint") == "image":
        src = (((d.get("preview") or {}).get("images") or [{}])[0].get("source") or {}).get("url")
        if src:
            return [html.unescape(src)]
    return []


def skip_reason(d: dict) -> str | None:
    if d.get("over_18"):
        return "nsfw"
    if d.get("spoiler"):
        return "spoiler"
    if d.get("is_video") or d.get("post_hint") in ("hosted:video", "rich:video"):
        return "video"
    if d.get("removed_by_category") or d.get("author") in (None, "[deleted]"):
        return "removed"
    if d.get("stickied") or d.get("crosspost_parent"):
        return "stickied/crosspost"
    return None


def listing(client: Client, sub: str, sort: str, limit: int, t: str = "day"):
    after = None
    fetched = 0
    while fetched < limit:
        params = {"limit": min(100, limit - fetched)}
        if sort == "top":
            params["t"] = t
        if after:
            params["after"] = after
        data = client.get(f"/r/{sub}/{sort}", **params)["data"]
        kids = data.get("children") or []
        for k in kids:
            yield k["data"]
        fetched += len(kids)
        after = data.get("after")
        if not after or not kids:
            return


def iter_posts(client: Client, sub: str, limit: int, known: set[str], min_score: int = 20,
               sort: str = "top", t: str = "day"):
    """Yield up to `limit` new image posts from r/<sub>, best first."""
    sub = sub.strip().removeprefix("r/").strip("/")
    yielded = 0
    skipped: dict[str, int] = {}
    # Look at up to 4x the limit, since many posts are text or links.
    for d in listing(client, sub, sort, max(limit * 4, 25), t):
        if yielded >= limit:
            break
        pid = f"reddit_{d['id']}"
        if pid in known:
            continue
        why = skip_reason(d)
        if not why and (d.get("score") or 0) < min_score:
            why = "low score"
        urls = [] if why else image_urls(d)
        if not why and not urls:
            why = "not an image"
        if why:
            skipped[why] = skipped.get(why, 0) + 1
            continue
        media = []
        for u in urls:
            try:
                img = fetch_image(u)
                if min(img.size) >= MIN_SIDE:
                    media.append(ScrapedMedia(image=img))
            except Exception as e:  # noqa: BLE001
                log.info("  r/%s %s: image %s unreadable: %s", sub, d["id"], u, e)
        if not media:
            skipped["image failed"] = skipped.get("image failed", 0) + 1
            continue
        title = d.get("title") or ""
        flair = d.get("link_flair_text") or ""
        caption = " · ".join(filter(None, [title, flair and f"[{flair}]", f"r/{sub} by u/{d.get('author')}"]))
        yielded += 1
        yield ScrapedPost(
            platform_post_id=pid,
            url=f"https://www.reddit.com{d.get('permalink', '')}",
            caption=caption,
            hashtags=re.findall(r"#(\w+)", title),
            posted_at=datetime.fromtimestamp(d["created_utc"], timezone.utc) if d.get("created_utc") else None,
            like_count=d.get("score"),
            is_video=False,
            media=media,
        )
    if skipped:
        log.info("  r/%s skipped: %s", sub, ", ".join(f"{k} {v}" for k, v in sorted(skipped.items())))
