"""Seed influencers from seed/influencers.csv and queue one scrape job each.

CSV columns: platform,handle,post_limit[,gender]   (lines starting with # are skipped)
For Pinterest, handle is a board path like "username/board-name" or a full URL.
For Reddit, handle is a subreddit name like "streetwear"; post_limit is the most new posts per run.
For Pexels, handle is a search ("men street style"); for Bluesky, a hashtag without the # ("menswear").
"""
from __future__ import annotations

import csv
import pathlib
import sys

from .common import log, sb


def enqueue(client, platform: str, handle: str, post_limit: int = 150, gender: str | None = None) -> str:
    handle = handle.strip().lstrip("@").rstrip("/")
    if platform == "reddit":  # subreddit name, e.g. "r/streetwear" -> "streetwear"
        handle = handle.split("reddit.com/")[-1].removeprefix("r/").strip("/").lower()
    elif platform == "bluesky":  # hashtag without the #, e.g. "menswear"; or a search with spaces
        handle = handle.lstrip("#").lower()
    elif platform == "pexels":  # a search, e.g. "men street style"
        handle = " ".join(handle.lower().split())
    row = {"platform": platform, "handle": handle, "post_limit": post_limit, "status": "queued"}
    if gender in ("men", "women"):
        row["gender"] = gender
    inf = client.table("influencers").upsert(
        row,
        on_conflict="platform,handle").execute().data[0]
    if platform in ("reddit", "pexels", "bluesky"):
        return inf["id"]  # no queue for these: every scheduled run visits every source
    client.table("jobs").insert({"type": "scrape",
                                 "payload": {"influencer_id": inf["id"], "platform": platform}}).execute()
    return inf["id"]


def main(path: str = "seed/influencers.csv", only_platform: str | None = None) -> int:
    client = sb()
    p = pathlib.Path(path)
    if not p.exists():
        p = pathlib.Path(__file__).resolve().parents[2] / path
    rows = [r for r in csv.reader(l for l in p.read_text().splitlines() if l.strip() and not l.startswith("#"))]
    for platform, handle, *rest in rows[1:] if rows and rows[0][0] == "platform" else rows:
        if only_platform and platform.strip() not in only_platform.split(","):
            continue
        enqueue(client, platform.strip(), handle, int(rest[0]) if rest and rest[0].strip() else 150,
                rest[1].strip().lower() if len(rest) > 1 else None)
        log.info("Queued %s %s", platform, handle)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
