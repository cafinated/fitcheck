"""Shared helpers: Supabase client, image processing, uploads, job bookkeeping."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import pathlib
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

import imagehash
import requests
from PIL import Image, ImageOps
from supabase import Client, create_client

log = logging.getLogger("fitcheck")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

BUCKET = "outfits"
FULL_PX = 1080
THUMB_PX = 400
VOCAB_PATH = pathlib.Path(__file__).resolve().parents[2] / "vocab" / "vocab.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def sb() -> Client:
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])


def polite_sleep(lo: float = 5, hi: float = 20) -> None:
    time.sleep(random.uniform(lo, hi))


@dataclass
class ScrapedMedia:
    """One photo (or one picked video frame) ready to upload."""
    image: Image.Image
    source: str = "photo"          # photo | video_frame
    frame_ts: float | None = None


@dataclass
class ScrapedPost:
    platform_post_id: str
    url: str | None
    caption: str | None
    hashtags: list[str]
    posted_at: datetime | None
    like_count: int | None
    is_video: bool
    media: list[ScrapedMedia] = field(default_factory=list)


def to_webp(img: Image.Image, max_w: int, quality: int) -> tuple[bytes, int, int]:
    img = ImageOps.exif_transpose(img).convert("RGB")
    if img.width > max_w:
        img = img.resize((max_w, round(img.height * max_w / img.width)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=quality, method=5)
    return buf.getvalue(), img.width, img.height


def fetch_image(url: str, session: requests.Session | None = None) -> Image.Image:
    s = session or requests
    r = s.get(url, headers={"User-Agent": UA}, timeout=60)
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content))


def existing_post_ids(client: Client, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    out: set[str] = set()
    for i in range(0, len(ids), 200):
        res = client.table("posts").select("platform_post_id").in_("platform_post_id", ids[i:i + 200]).execute()
        out |= {r["platform_post_id"] for r in res.data}
    return out


def save_post(client: Client, influencer: dict, post: ScrapedPost) -> int:
    """Upload a post's media and insert rows. Returns number of images saved."""
    if not post.media:
        return 0
    prow = client.table("posts").upsert({
        "influencer_id": influencer["id"],
        "platform_post_id": post.platform_post_id,
        "url": post.url,
        "caption": post.caption,
        "hashtags": [h.lower().lstrip("#") for h in post.hashtags][:60],
        "posted_at": post.posted_at.astimezone(timezone.utc).isoformat() if post.posted_at else None,
        "like_count": post.like_count,
        "is_video": post.is_video,
    }, on_conflict="platform_post_id").execute().data[0]

    safe_id = hashlib.sha1(post.platform_post_id.encode()).hexdigest()[:16]
    base = f"{influencer['platform']}/{influencer['handle']}/{safe_id}"
    rows = []
    for n, m in enumerate(post.media):
        full, w, h = to_webp(m.image, FULL_PX, 80)
        thumb, _, _ = to_webp(m.image, THUMB_PX, 70)
        fpath, tpath = f"{base}/{n}.webp", f"thumbs/{base}/{n}.webp"
        store = client.storage.from_(BUCKET)
        opts = {"content-type": "image/webp", "upsert": "true"}
        store.upload(fpath, full, opts)
        store.upload(tpath, thumb, opts)
        rows.append({
            "post_id": prow["id"], "idx": n, "source": m.source, "frame_ts": m.frame_ts,
            "storage_path": fpath, "thumb_path": tpath, "width": w, "height": h,
            "phash": str(imagehash.phash(m.image.convert("RGB"))),
        })
    client.table("images").upsert(rows, on_conflict="post_id,idx").execute()
    return len(rows)


def set_influencer(client: Client, influencer_id: str, **fields) -> None:
    client.table("influencers").update(fields).eq("id", influencer_id).execute()


def finish_job(client: Client, job: dict, ok: bool, error: str | None = None, retry_minutes: int = 30) -> None:
    if ok:
        client.table("jobs").update({"status": "done", "error": None, "updated_at": now()}).eq("id", job["id"]).execute()
    elif job["attempts"] < 3:
        run_after = datetime.fromtimestamp(time.time() + retry_minutes * 60 * job["attempts"], timezone.utc).isoformat()
        client.table("jobs").update({"status": "queued", "error": error, "run_after": run_after,
                                     "updated_at": now()}).eq("id", job["id"]).execute()
    else:
        client.table("jobs").update({"status": "failed", "error": error, "updated_at": now()}).eq("id", job["id"]).execute()


def get_setting(client: Client, key: str, default=None):
    res = client.table("settings").select("value").eq("key", key).execute().data
    return res[0]["value"] if res else default


def put_setting(client: Client, key: str, value) -> None:
    client.table("settings").upsert({"key": key, "value": value}).execute()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def trigger_tagger() -> None:
    """Ask the Modal tagger to process untagged images (fire and forget)."""
    url = os.environ.get("MODAL_TRIGGER_URL")
    if not url:
        log.info("MODAL_TRIGGER_URL not set; the tagger's own schedule will pick images up.")
        return
    try:
        requests.post(url, headers={"Authorization": f"Bearer {os.environ.get('FITCHECK_API_TOKEN', '')}"}, timeout=30)
    except requests.RequestException as e:  # noqa: BLE001
        log.warning("Could not trigger tagger: %s", e)


def load_vocab() -> dict:
    return json.loads(VOCAB_PATH.read_text())
