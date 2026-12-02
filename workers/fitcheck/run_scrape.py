"""Claim scrape jobs from the Supabase queue and run them.

  python -m fitcheck.run_scrape --platform instagram --max-jobs 1
  python -m fitcheck.run_scrape --platform pinterest --max-jobs 5
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone

import instaloader

from . import instagram, pinterest, viewer
from .common import (fetch_image, finish_job, get_setting, log, now, put_setting, save_post, sb,
                     set_influencer, to_webp, trigger_tagger, BUCKET)


def known_ids(client, influencer_id: str) -> set[str]:
    out, start = set(), 0
    while True:
        rows = (client.table("posts").select("platform_post_id").eq("influencer_id", influencer_id)
                .range(start, start + 999).execute().data)
        out |= {r["platform_post_id"] for r in rows}
        if len(rows) < 1000:
            return out
        start += 1000


def ig_blocked(client) -> bool:
    until = get_setting(client, "ig_blocked_until")
    return bool(until) and datetime.fromisoformat(until) > datetime.now(timezone.utc)


def save_avatar(client, inf: dict) -> None:
    if inf.get("avatar_path") or inf["platform"] != "instagram":
        return
    try:
        meta = instagram.profile_meta(inf["handle"], client)
        data, _, _ = to_webp(fetch_image(meta["avatar_url"]), 160, 80)
        path = f"avatars/{inf['handle']}.webp"
        client.storage.from_(BUCKET).upload(path, data, {"content-type": "image/webp", "upsert": "true"})
        set_influencer(client, inf["id"], avatar_path=path, display_name=meta["display_name"])
    except Exception as e:  # noqa: BLE001
        log.info("No avatar for @%s: %s", inf["handle"], e)


def run_job(client, job: dict) -> None:
    inf = client.table("influencers").select("*").eq("id", job["payload"]["influencer_id"]).single().execute().data
    log.info("Scraping %s @%s (limit %s)", inf["platform"], inf["handle"], inf["post_limit"])
    set_influencer(client, inf["id"], status="scraping", last_error=None)
    known = known_ids(client, inf["id"])
    saved_posts = saved_images = 0

    def consume(posts):
        nonlocal saved_posts, saved_images
        for post in posts:
            n = save_post(client, inf, post)
            if n:
                saved_posts += 1
                saved_images += n
                known.add(post.platform_post_id)
                if saved_posts % 10 == 0:
                    log.info("  %d posts, %d images so far", saved_posts, saved_images)

    if inf["platform"] == "pinterest":
        consume(pinterest.iter_posts(inf["handle"], inf["post_limit"], known))
    else:
        route = "viewer" if ig_blocked(client) else "instaloader"
        if route == "instaloader":
            try:
                consume(instagram.iter_posts(inf["handle"], inf["post_limit"], known, client))
                put_setting(client, "ig_status", {"state": "ok", "at": now()})
                save_avatar(client, inf)
            except instagram.Blocked as e:
                rate_limited = "429" in str(e) and not any(w in str(e).lower() for w in ("checkpoint", "challenge", "login"))
                pause = 2 if rate_limited else 24
                log.warning("Instagram %s (%s). Pausing it for %sh, using viewer site.",
                            "rate-limited us" if rate_limited else "blocked the burner account", e, pause)
                put_setting(client, "ig_blocked_until", (datetime.now(timezone.utc) + timedelta(hours=pause)).isoformat())
                put_setting(client, "ig_last_block", {"at": now(), "error": str(e)[:500]})
                put_setting(client, "ig_status", {"state": "rate_limited" if rate_limited else "needs_login",
                                                  "at": now(), "error": str(e)[:300]})
                route = "viewer"
        if route == "viewer":
            remaining = max(inf["post_limit"] - saved_posts, 0)
            consume(viewer.iter_posts(inf["handle"], remaining, known, get_setting(client, "viewer")))

    log.info("Done @%s: %d new posts, %d images", inf["handle"], saved_posts, saved_images)
    if not saved_images and not known and inf["platform"] == "instagram" and ig_blocked(client):
        # Nothing saved because the account is blocked: wait for a fresh login instead of failing.
        set_influencer(client, inf["id"], status="queued", last_error="Waiting for a new Instagram login (see top of this page)")
        client.table("jobs").insert({"type": "scrape", "payload": job["payload"],
                                     "run_after": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()}).execute()
        return
    set_influencer(client, inf["id"], status="tagging" if saved_images or known else "failed",
                   last_scraped_at=now(),
                   last_error=None if (saved_images or known) else "No posts found")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", choices=["instagram", "pinterest"], required=True)
    ap.add_argument("--max-jobs", type=int, default=1)
    args = ap.parse_args()
    client = sb()
    if os.environ.get("RESET_BLOCK") == "true":
        client.table("settings").delete().eq("key", "ig_blocked_until").execute()
        log.info("Cleared the Instagram block flag.")
    ran = 0
    while ran < args.max_jobs:
        res = client.rpc("claim_job_for", {"p_type": "scrape", "p_platform": args.platform}).execute().data
        if not res:
            log.info("No queued %s jobs.", args.platform)
            break
        job = res[0]
        ran += 1
        try:
            run_job(client, job)
            finish_job(client, job, ok=True)
        except (instaloader.exceptions.ProfileNotExistsException, ValueError) as e:
            client.table("influencers").update({"status": "failed", "last_error": str(e)}).eq(
                "id", job["payload"]["influencer_id"]).execute()
            job["attempts"] = 99
            finish_job(client, job, ok=False, error=str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            finish_job(client, job, ok=False, error=f"{type(e).__name__}: {e}"[:1000])
            client.table("influencers").update({"status": "failed" if job["attempts"] >= 3 else "queued",
                                                "last_error": str(e)[:500]}).eq(
                "id", job["payload"]["influencer_id"]).execute()
    if ran:
        trigger_tagger()
    return 0


if __name__ == "__main__":
    sys.exit(main())
