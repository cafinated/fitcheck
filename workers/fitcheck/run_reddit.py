"""Pull new outfit photos from every Reddit source (influencers with platform='reddit').

  python -m fitcheck.run_reddit                 # all subreddits
  python -m fitcheck.run_reddit --only streetwear

Unlike Instagram there is no queue to wait on: each scheduled run visits every subreddit, takes its best new
image posts from the last day, and hands them to the tagger. Optional tuning lives in the `reddit` setting, e.g.
  {"min_score": 20, "sort": "top", "t": "day", "min_score_by_sub": {"streetwear": 100}}
"""
from __future__ import annotations

import argparse
import sys
import traceback

from . import reddit
from .common import get_setting, log, now, put_setting, save_post, sb, set_influencer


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
    ap.add_argument("--only", help="one subreddit name")
    args = ap.parse_args()
    client = sb()
    try:
        api = reddit.Client()
        api._auth()
    except reddit.NoCredentials as e:
        log.warning("Reddit is not set up yet: %s. Add the REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET secrets "
                    "(see README, 'Reddit'). Nothing to do.", e)
        put_setting(client, "reddit_status", {"state": "needs_credentials", "at": now(), "error": str(e)[:300]})
        return 0

    cfg = get_setting(client, "reddit", {}) or {}
    q = client.table("influencers").select("*").eq("platform", "reddit")
    if args.only:
        q = q.eq("handle", args.only.removeprefix("r/").lower())
    subs = q.execute().data
    if not subs:
        log.info("No Reddit sources yet. Add rows like 'reddit,streetwear,40,men' to seed/influencers.csv and run Seed.")
        return 0

    # "Get new posts" on the site queues a job; this run serves it.
    client.table("jobs").update({"status": "done", "updated_at": now()}).eq("type", "scrape").eq(
        "status", "queued").eq("payload->>platform", "reddit").execute()

    total = 0
    for inf in subs:
        sub = inf["handle"]
        min_score = int((cfg.get("min_score_by_sub") or {}).get(sub, cfg.get("min_score", 20)))
        set_influencer(client, inf["id"], status="scraping", last_error=None)
        saved_posts = saved_images = 0
        known = known_ids(client, inf["id"])
        try:
            for post in reddit.iter_posts(api, sub, inf["post_limit"], known, min_score=min_score,
                                          sort=cfg.get("sort", "top"), t=cfg.get("t", "day")):
                n = save_post(client, inf, post)
                if n:
                    saved_posts += 1
                    saved_images += n
                    known.add(post.platform_post_id)
            log.info("r/%s: %d new posts, %d images", sub, saved_posts, saved_images)
            set_influencer(client, inf["id"], status="tagging" if (saved_images or known) else "ready",
                           last_scraped_at=now(), last_error=None)
            total += saved_images
        except Exception as e:  # noqa: BLE001  one bad subreddit shouldn't stop the others
            traceback.print_exc()
            set_influencer(client, inf["id"], status="tagging" if known else "failed",
                           last_error=f"{type(e).__name__}: {e}"[:500])
    put_setting(client, "reddit_status", {"state": "ok", "at": now(), "images": total})
    log.info("Reddit run done: %d new images across %d subreddits", total, len(subs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
