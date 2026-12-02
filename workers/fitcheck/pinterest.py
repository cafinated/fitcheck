"""Pinterest boards and profiles via gallery-dl (no login needed)."""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import tempfile
from datetime import datetime

from PIL import Image

from .common import ScrapedMedia, ScrapedPost, log
from .frames import pick_frames


def iter_posts(target: str, limit: int, known: set[str]):
    url = target if target.startswith("http") else f"https://www.pinterest.com/{target.strip('/')}/"
    with tempfile.TemporaryDirectory() as tmp:
        cmd = ["gallery-dl", "--write-metadata", "--range", f"1-{limit}", "-D", tmp,
               "-o", "videos=true", url]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        if proc.returncode not in (0, 4):  # 4 = some items failed
            log.warning("gallery-dl exit %s: %s", proc.returncode, proc.stderr[-500:])
        for meta_path in sorted(pathlib.Path(tmp).glob("*.json")):
            meta = json.loads(meta_path.read_text())
            pid = f"pin_{meta.get('id')}"
            if pid in known:
                continue
            media_path = pathlib.Path(str(meta_path)[:-5])
            if not media_path.exists():
                continue
            is_video = media_path.suffix.lower() in (".mp4", ".m3u8", ".mov")
            try:
                media = pick_frames(media_path) if is_video else [ScrapedMedia(image=Image.open(media_path))]
            except Exception as e:  # noqa: BLE001
                log.warning("Pin %s unreadable: %s", pid, e)
                continue
            desc = " ".join(filter(None, [meta.get("title"), meta.get("description"), meta.get("grid_title")]))
            created = meta.get("created_at")
            try:
                posted = datetime.strptime(created, "%a, %d %b %Y %H:%M:%S %z") if created else None
            except ValueError:
                posted = None
            yield ScrapedPost(
                platform_post_id=pid,
                url=f"https://www.pinterest.com/pin/{meta.get('id')}/",
                caption=desc or None,
                hashtags=re.findall(r"#(\w+)", desc or ""),
                posted_at=posted, like_count=None, is_video=is_video, media=media,
            )
