"""Upsert vocab/vocab.json into the tags table (safe to re-run)."""
from __future__ import annotations

import sys

from .common import load_vocab, log, sb


def rows_from_vocab(v: dict) -> list[dict]:
    rows = []
    for g in v["garment_types"]:
        rows.append({"kind": "garment", "name": g["name"], "synonyms": g.get("synonyms", []),
                     "prompt": g.get("prompt"), "category": g["category"]})
    for a in v["accessories"]:
        rows.append({"kind": "accessory", "name": a["name"], "synonyms": a.get("synonyms", []),
                     "prompt": a.get("prompt"), "category": "accessory"})
    for c in v["colors"]:
        rows.append({"kind": "color", "name": c["name"], "synonyms": c.get("synonyms", []), "prompt": None, "category": None})
    for kind, key in [("pattern", "patterns"), ("fabric", "fabrics"), ("fit", "fits"), ("sleeve", "sleeves"),
                      ("neckline", "necklines"), ("length", "lengths"), ("style", "styles"), ("vibe", "vibes"),
                      ("palette", "palettes"), ("gender", "genders")]:
        rows += [{"kind": kind, "name": n, "synonyms": [], "prompt": None, "category": None} for n in v[key]]
    for o in v["occasions"]:
        rows.append({"kind": "occasion", "name": o["name"], "synonyms": o.get("hashtags", []),
                     "prompt": o.get("prompt"), "category": None})
    for s in v["seasons"]:
        rows.append({"kind": "season", "name": s["name"], "synonyms": [], "prompt": s.get("prompt"), "category": None})
    return rows


def main() -> int:
    rows = rows_from_vocab(load_vocab())
    sb().table("tags").upsert(rows, on_conflict="kind,name").execute()
    log.info("Synced %d tags.", len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
