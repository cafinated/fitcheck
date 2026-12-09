"""Pull new photos from API-based sources (Pexels, Bluesky). Every run visits every source of that platform.

  python -m fitcheck.run_sources --platform pexels
  python -m fitcheck.run_sources --platform bluesky --only menswear

Tuning lives in the settings table under the platform's name, e.g. bluesky: {"min_likes": 5, "sort": "top"}.
"""
from __future__ import annotations

import argparse
import sys
import traceback

from . import bluesky, pexels
from .common import get_setting, log, now, put_setting, save_post, sb, set_influencer

MODULES = {"pexels": pexels, "bluesky": bluesky}


def known_ids(client, influencer_id: str) -> set[str]:
    out, start = set(), 0
    while True:
        rows = (client.table("posts").select("platform_post_id").eq("influencer_id", influencer_id)
                .range(start, start + 999).execute().data)
        out |= {r["platform_post_id"] for r in rows}
        if len(rows) < 1000:
            return out
        start += 1000


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", choices=sorted(MODULES), required=True)
    ap.add_argument("--only", help="one source handle")
    args = ap.parse_args()
    mod, plat = MODULES[args.platform], args.platform
    client = sb()
    try:
        api = mod.Client()
        api.check()
    except mod.NoCredentials as e:
        log.warning("%s is not set up yet: %s (see README). Nothing to do.", plat, e)
        put_setting(client, f"{plat}_status", {"state": "needs_credentials", "at": now(), "error": str(e)[:300]})
        return 0

    cfg = get_setting(client, plat, {}) or {}
    q = client.table("influencers").select("*").eq("platform", plat)
    if args.only:
        q = q.eq("handle", args.only)
    sources = q.execute().data
    if not sources:
        log.info("No %s sources yet. Add rows to seed/influencers.csv.", plat)
        return 0
    # "Get new posts" on the site queues a job; this run serves it.
    client.table("jobs").update({"status": "done", "updated_at": now()}).eq("type", "scrape").eq(
        "status", "queued").eq("payload->>platform", plat).execute()

    total = 0
    for inf in sources:
        set_influencer(client, inf["id"], status="scraping", last_error=None)
        saved_posts = saved_images = 0
        known = known_ids(client, inf["id"])
        try:
            for post in mod.iter_posts(api, inf["handle"], inf["post_limit"], known, cfg):
                n = save_post(client, inf, post)
                known.add(post.platform_post_id)
                if n:
                    saved_posts += 1
                    saved_images += n
            log.info("%s %s: %d new posts, %d images", plat, inf["handle"], saved_posts, saved_images)
            set_influencer(client, inf["id"], status="tagging" if (saved_images or known) else "ready",
                           last_scraped_at=now(), last_error=None)
            total += saved_images
        except mod.NoCredentials as e:
            log.warning("%s %s skipped: %s", plat, inf["handle"], e)
            set_influencer(client, inf["id"], status="tagging" if known else "queued", last_error=str(e)[:500])
        except Exception as e:  # noqa: BLE001  one bad source shouldn't stop the others
            traceback.print_exc()
            set_influencer(client, inf["id"], status="tagging" if known else "failed",
                           last_error=f"{type(e).__name__}: {e}"[:500])
    put_setting(client, f"{plat}_status", {"state": "ok", "at": now(), "images": total})
    log.info("%s run done: %d new images across %d sources", plat, total, len(sources))
    return 0


if __name__ == "__main__":
    sys.exit(main())
