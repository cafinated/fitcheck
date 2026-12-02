"""Pick outfit frames from a video without storing the video.

Candidates: one frame at each scene change plus one every 2 seconds (max 30).
We keep up to 6 sharp, visually distinct frames here; the tagger later keeps
the best 3 by its outfit score and deletes the rest.
"""
from __future__ import annotations

import pathlib
import subprocess
import tempfile

import imagehash
import numpy as np
import requests
from PIL import Image, ImageFilter

from .common import UA, ScrapedMedia, log

MAX_CANDIDATES = 30
KEEP = 6
MIN_HASH_DISTANCE = 12


def _sharpness(img: Image.Image) -> float:
    g = img.convert("L").resize((256, round(256 * img.height / img.width)))
    edges = np.asarray(g.filter(ImageFilter.FIND_EDGES), dtype=np.float32)
    return float(edges.var())


def pick_frames(video: str | pathlib.Path) -> list[ScrapedMedia]:
    """`video` is a URL or a local file path."""
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = pathlib.Path(tmp)
        if isinstance(video, pathlib.Path) or not str(video).startswith("http"):
            vid = pathlib.Path(video)
        else:
            vid = tmpd / "v.mp4"
            with requests.get(str(video), headers={"User-Agent": UA}, stream=True, timeout=120) as r:
                r.raise_for_status()
                with open(vid, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
        # Frames on scene change OR every 2 seconds; showinfo prints timestamps.
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "info", "-i", str(vid),
               "-vf", "select='gt(scene\\,0.3)+isnan(prev_selected_t)+gte(t-prev_selected_t\\,2)',showinfo",
               "-vsync", "vfr", "-frames:v", str(MAX_CANDIDATES), "-q:v", "3", str(tmpd / "f_%03d.jpg")]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        times = [float(line.split("pts_time:")[1].split()[0])
                 for line in proc.stderr.splitlines() if "pts_time:" in line]
        files = sorted(tmpd.glob("f_*.jpg"))
        if not files:
            log.warning("No frames extracted: %s", proc.stderr[-400:])
            return []
        scored = []
        for i, fp in enumerate(files):
            img = Image.open(fp).convert("RGB")
            img.load()
            scored.append((_sharpness(img), times[i] if i < len(times) else None, img))
        scored.sort(key=lambda t: t[0], reverse=True)
        kept: list[ScrapedMedia] = []
        hashes = []
        for sharp, ts, img in scored:
            h = imagehash.phash(img)
            if any(h - other < MIN_HASH_DISTANCE for other in hashes):
                continue
            hashes.append(h)
            kept.append(ScrapedMedia(image=img, source="video_frame", frame_ts=ts))
            if len(kept) >= KEEP:
                break
        return kept
