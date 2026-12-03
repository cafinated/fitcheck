"""Instagram via Instaloader, logged in with a throwaway account's saved session.

Secrets (GitHub Actions):
  IG_USERNAME      the burner account's username
  IG_SESSION_B64   base64 of the session file created with `instaloader --login`
Without them it runs logged out, which only works for a handful of posts.
"""
from __future__ import annotations

import base64
import os
import random
import tempfile
import time
from typing import Iterator

import instaloader
from instaloader import exceptions as ix

from .common import ScrapedMedia, ScrapedPost, fetch_image, get_setting, log, now, put_setting
from .frames import pick_frames


class Blocked(Exception):
    """Instagram challenged or rate-limited us; switch to the backup route."""


class FailFastRateController(instaloader.RateController):
    """Give up on a 429 instead of sleeping for up to an hour.

    Instaloader's default waits out a 429 silently, which made a run sit for the
    whole job timeout. We'd rather fall back and let the next scheduled run retry.
    """

    def handle_429(self, query_type: str) -> None:
        raise ix.TooManyRequestsException(f"429 Too Many Requests ({query_type})")

    def sleep(self, secs: float) -> None:
        if secs > 120:
            raise ix.TooManyRequestsException(f"429: Instagram wants a {round(secs)}s pause")
        time.sleep(secs)


def make_loader(client=None) -> instaloader.Instaloader:
    """Log in, preferring a saved session so we don't log in on every run.

    Order: session cached in Supabase settings -> IG_SESSION_B64 secret ->
    IG_USERNAME + IG_PASSWORD (then cache the new session) -> logged out.
    """
    L = instaloader.Instaloader(
        download_pictures=False, download_videos=False, download_video_thumbnails=False,
        download_geotags=False, download_comments=False, save_metadata=False, compress_json=False,
        quiet=True, max_connection_attempts=2, request_timeout=60,
        rate_controller=lambda ctx: FailFastRateController(ctx),
    )
    user = os.environ.get("IG_USERNAME")
    if not user:
        log.warning("No IG_USERNAME secret; running logged out (expect very few posts).")
        return L
    path = os.path.join(tempfile.gettempdir(), f"session-{user}")
    cached = get_setting(client, "ig_session") if client else None
    for label, blob in (("cached session", (cached or {}).get("b64") if (cached or {}).get("user") == user else None),
                        ("IG_SESSION_B64", os.environ.get("IG_SESSION_B64"))):
        if not blob:
            continue
        with open(path, "wb") as f:
            f.write(base64.b64decode(blob))
        L.load_session_from_file(user, path)
        try:
            if L.test_login():
                log.info("Logged in to Instagram with %s.", label)
                return L
        except Exception as e:  # noqa: BLE001
            log.info("%s did not work: %s", label, e)
        L.context._session.cookies.clear()  # noqa: SLF001 - reset before trying the next way
    # Cookies copied from a browser where the throwaway account is logged in:
    # first the one pasted in the app (Influencers page), then the GitHub secret.
    pasted = (get_setting(client, "ig_cookie") or {}) if client else {}
    for label, sid, csrf in (("cookie pasted in the app", pasted.get("sessionid"), pasted.get("csrftoken")),
                             ("IG_SESSIONID secret", os.environ.get("IG_SESSIONID"), os.environ.get("IG_CSRFTOKEN"))):
        if not sid:
            continue
        from urllib.parse import unquote
        sid = unquote(sid.strip())
        cookies = {"sessionid": sid, "ds_user_id": sid.split(":")[0]}
        # Instaloader needs a csrftoken; any value works as long as cookie and header match.
        cookies["csrftoken"] = csrf.strip() if csrf else __import__("secrets").token_hex(16)
        L.load_session(user, cookies)
        try:
            if L.test_login():
                log.info("Logged in to Instagram with the %s.", label)
                _cache(L, user, path, client)
                return L
        except Exception as e:  # noqa: BLE001
            log.info("The %s did not work: %s", label, e)
        L.context._session.cookies.clear()  # noqa: SLF001
    password = os.environ.get("IG_PASSWORD")
    if not password:
        raise Blocked("No working session and no IG_PASSWORD secret")
    try:
        L.login(user, password)
    except ix.TwoFactorAuthRequiredException as e:
        raise Blocked("The throwaway account has two-factor login on. Turn it off, or add IG_SESSION_B64 (see README).") from e
    except (ix.BadCredentialsException, ix.InvalidArgumentException) as e:
        raise ValueError(f"Instagram rejected the throwaway login: {e}") from e
    except (ix.LoginException, ix.ConnectionException) as e:
        raise Blocked(f"Instagram asked for a security check on login ({e}). Open the throwaway account in the "
                      "Instagram app, approve the login, then re-run. Or add IG_SESSION_B64 (see README).") from e
    _cache(L, user, path, client)
    log.info("Logged in to Instagram with username and password; session cached for next runs.")
    return L


def _cache(L, user, path, client) -> None:
    L.save_session_to_file(path)
    if client:
        put_setting(client, "ig_status", {"state": "ok", "at": now()})
        with open(path, "rb") as f:
            put_setting(client, "ig_session", {"user": user, "b64": base64.b64encode(f.read()).decode()})


def iter_posts(handle: str, limit: int, known: set[str], client=None) -> Iterator[ScrapedPost]:
    L = make_loader(client)
    try:
        profile = _profile(L, handle)
    except ix.ProfileNotExistsException:
        raise
    except ix.TooManyRequestsException as e:
        # The profile lookup endpoint is throttled on its own; the feed endpoint often still works.
        log.info("Profile lookup throttled (%s); reading the feed by username instead.", e)
        yield from _iter_feed(L, handle, limit, known)
        return
    except (ix.LoginRequiredException, ix.ConnectionException, ix.QueryReturnedBadRequestException,
            ix.TooManyRequestsException, ix.AbortDownloadException) as e:
        raise Blocked(str(e)) from e
    if profile.is_private:
        raise ValueError(f"@{handle} is private")

    seen = 0
    try:
        for post in profile.get_posts():
            if seen >= limit:
                break
            seen += 1
            if post.shortcode in known:
                if len(known) >= limit:
                    # --fast-update behaviour: stop at the first post we already have.
                    log.info("Reached already-saved post %s, stopping.", post.shortcode)
                    break
                continue  # an earlier run stopped part-way: skip what we have and keep going
            yield _convert(post)
            time.sleep(random.uniform(3, 8))
    except (ix.LoginRequiredException, ix.QueryReturnedBadRequestException, ix.TooManyRequestsException,
            ix.AbortDownloadException) as e:
        raise Blocked(str(e)) from e
    except ix.ConnectionException as e:
        if any(code in str(e) for code in ("401", "403", "429", "checkpoint", "challenge")):
            raise Blocked(str(e)) from e
        raise


def _profile(L: instaloader.Instaloader, handle: str) -> instaloader.Profile:
    """Look up a profile through the logged-in API.

    Instaloader's default lookup loads the profile web page without the login,
    which Instagram redirects to its login page for cloud servers.
    """
    if L.context.is_logged_in:
        # Same endpoint on two hosts: the web app's (www) and the phone app's (i.).
        routes = (
            ("www", lambda: L.context.get_json("api/v1/users/web_profile_info/", {"username": handle})),
            ("iphone", lambda: L.context.get_iphone_json(f"api/v1/users/web_profile_info/?username={handle}", {})),
        )
        limited = 0
        for name, fetch in routes:
            try:
                user = (fetch().get("data") or {}).get("user")
                if user:
                    log.info("Found @%s through the %s profile lookup.", handle, name)
                    return instaloader.Profile(L.context, user)
                raise ix.ProfileNotExistsException(f"@{handle} not found")
            except ix.ProfileNotExistsException:
                raise
            except Exception as e:  # noqa: BLE001
                log.info("The %s profile lookup failed (%s).", name, str(e)[:200])
                limited += "429" in str(e)
        if limited == len(routes):
            # The page lookup below only redirects to login, which would read as a ban.
            raise ix.TooManyRequestsException("429 Too Many Requests on every profile lookup")
    return instaloader.Profile.from_username(L.context, handle)


def _iter_feed(L: instaloader.Instaloader, handle: str, limit: int, known: set[str]) -> Iterator[ScrapedPost]:
    """Read posts from the phone app's feed-by-username endpoint, which skips the profile lookup."""
    seen, max_id = 0, None
    try:
        while seen < limit:
            params = {"count": 12}
            if max_id:
                params["max_id"] = max_id
            data = L.context.get_iphone_json(f"api/v1/feed/user/{handle}/username/", params)
            items = data.get("items") or []
            if not items:
                if seen == 0 and (data.get("user") or {}).get("is_private"):
                    raise ValueError(f"@{handle} is private")
                break
            for item in items:
                if seen >= limit:
                    return
                seen += 1
                if item.get("code") in known:
                    if len(known) >= limit:
                        log.info("Reached already-saved post %s, stopping.", item.get("code"))
                        return
                    continue  # an earlier run stopped part-way: skip what we have and keep going
                yield _convert_item(item)
                time.sleep(random.uniform(3, 8))
            if not data.get("more_available"):
                break
            max_id = data.get("next_max_id")
            time.sleep(random.uniform(4, 9))
    except (ix.LoginRequiredException, ix.QueryReturnedBadRequestException, ix.TooManyRequestsException,
            ix.AbortDownloadException) as e:
        raise Blocked(str(e)) from e
    except ix.ConnectionException as e:
        if any(code in str(e) for code in ("401", "403", "429", "checkpoint", "challenge")):
            raise Blocked(str(e)) from e
        raise


def _best(versions: list | None) -> str | None:
    return max(versions, key=lambda v: v.get("width", 0) * v.get("height", 0)).get("url") if versions else None


def _convert_item(item: dict) -> ScrapedPost:
    """Same as _convert, for a raw item from the phone app API."""
    from datetime import datetime, timezone
    import re
    nodes = item.get("carousel_media") or [item]
    media: list[ScrapedMedia] = []
    for n in nodes:
        try:
            vid = _best(n.get("video_versions")) if n.get("media_type") == 2 else None
            img = _best((n.get("image_versions2") or {}).get("candidates"))
            if vid:
                media.extend(pick_frames(vid))
            elif img:
                media.append(ScrapedMedia(image=fetch_image(img)))
        except Exception as e:  # noqa: BLE001
            log.warning("Skipping media in %s: %s", item.get("code"), e)
    caption = (item.get("caption") or {}).get("text")
    return ScrapedPost(
        platform_post_id=item["code"],
        url=f"https://www.instagram.com/p/{item['code']}/",
        caption=caption,
        hashtags=[h.lower() for h in re.findall(r"#(\w+)", caption or "")],
        posted_at=datetime.fromtimestamp(item["taken_at"], timezone.utc) if item.get("taken_at") else None,
        like_count=item.get("like_count"),
        is_video=item.get("media_type") == 2,
        media=media,
    )


def _convert(post: instaloader.Post) -> ScrapedPost:
    media: list[ScrapedMedia] = []
    nodes = list(post.get_sidecar_nodes()) if post.typename == "GraphSidecar" else None
    items = ([(n.is_video, n.display_url, n.video_url) for n in nodes] if nodes
             else [(post.is_video, post.url, post.video_url if post.is_video else None)])
    for is_video, img_url, vid_url in items:
        try:
            if is_video and vid_url:
                media.extend(pick_frames(vid_url))
            elif img_url:
                media.append(ScrapedMedia(image=fetch_image(img_url)))
        except Exception as e:  # noqa: BLE001 - one bad item shouldn't drop the post
            log.warning("Skipping media in %s: %s", post.shortcode, e)
    return ScrapedPost(
        platform_post_id=post.shortcode,
        url=f"https://www.instagram.com/p/{post.shortcode}/",
        caption=post.caption,
        hashtags=list(post.caption_hashtags or []),
        posted_at=post.date_utc.replace(tzinfo=__import__("datetime").timezone.utc),
        like_count=post.likes,
        is_video=post.is_video,
        media=media,
    )


def profile_meta(handle: str, client=None) -> dict:
    L = make_loader(client)
    p = _profile(L, handle)
    return {"display_name": p.full_name or handle, "avatar_url": p.profile_pic_url}
