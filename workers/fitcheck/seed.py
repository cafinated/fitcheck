"""Seed influencers from seed/influencers.csv and queue one scrape job each.

CSV columns: platform,handle,post_limit   (lines starting with # are skipped)
For Pinterest, handle is a board path like "username/board-name" or a full URL.
"""
from __future__ import annotations

import csv
import pathlib
import sys

from .common import log, sb


def enqueue(client, platform: str, handle: str, post_limit: int = 150) -> str:
    handle = handle.strip().lstrip("@").rstrip("/")
    inf = client.table("influencers").upsert(
        {"platform": platform, "handle": handle, "post_limit": post_limit, "status": "queued"},
        on_conflict="platform,handle").execute().data[0]
    client.table("jobs").insert({"type": "scrape",
                                 "payload": {"influencer_id": inf["id"], "platform": platform}}).execute()
    return inf["id"]


def main(path: str = "seed/influencers.csv") -> int:
    client = sb()
    p = pathlib.Path(path)
    if not p.exists():
        p = pathlib.Path(__file__).resolve().parents[2] / path
    rows = [r for r in csv.reader(l for l in p.read_text().splitlines() if l.strip() and not l.startswith("#"))]
    for platform, handle, *rest in rows[1:] if rows and rows[0][0] == "platform" else rows:
        enqueue(client, platform.strip(), handle, int(rest[0]) if rest and rest[0].strip() else 150)
        log.info("Queued %s %s", platform, handle)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
