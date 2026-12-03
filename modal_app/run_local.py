"""Run the tagger without Modal (used by the GitHub Actions "Tag photos" workflow).

  python modal_app/run_local.py tag [max_images]   tag untagged photos
  python modal_app/run_local.py cache-queries       pre-compute search embeddings for common searches
Needs SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.
"""
from __future__ import annotations

import sys

from tagger import Tagger  # noqa: E402  (modal_app/ is on sys.path when run as a script)


def cache_queries(t: Tagger) -> None:
    """The site embeds typed words to search by look; without a live model, look them up from this cache."""
    v = t.vocab.raw
    words = set()
    for g in v["garment_types"]:
        words.add(g["name"]); words.update(g.get("synonyms", []))
    for kind in ("patterns", "fabrics", "styles", "vibes"):
        words.update(v[kind])
    words.update(o["name"] for o in v["occasions"])
    colors = [c["name"] for c in v["colors"]]
    garments = [g["name"] for g in v["garment_types"]]
    queries = sorted(words | {f"{c} {g}" for c in colors for g in garments})
    have = set()
    start = 0
    while True:  # page through what's cached already
        rows = t.sb.table("query_cache").select("query").range(start, start + 999).execute().data
        have.update(r["query"] for r in rows)
        if len(rows) < 1000:
            break
        start += 1000
    todo = [q.lower() for q in queries if q.lower() not in have]
    print(f"{len(todo)} queries to embed")
    for i in range(0, len(todo), 256):
        chunk = todo[i:i + 256]
        emb = t._embed_text(chunk).cpu().numpy()
        t.sb.table("query_cache").upsert([{"query": q, "embedding": "[" + ",".join(f"{x:.5f}" for x in e) + "]"}
                                          for q, e in zip(chunk, emb)]).execute()
        print(f"cached {i + len(chunk)}")


if __name__ == "__main__":
    t = Tagger()
    t.load()
    if sys.argv[1:2] == ["cache-queries"]:
        cache_queries(t)
    else:
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 5000
        print("tagged", t.tag_pending(max_images=n))
