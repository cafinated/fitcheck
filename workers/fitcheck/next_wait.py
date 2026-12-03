"""Print seconds until the next queued scrape job is due (0 if due now, -1 if none)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone

from .common import sb


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", required=True)
    args = ap.parse_args()
    rows = (sb().table("jobs").select("run_after").eq("type", "scrape").eq("status", "queued")
            .eq("payload->>platform", args.platform).order("run_after").limit(1).execute().data)
    if not rows:
        print(-1)
        return
    due = datetime.fromisoformat(rows[0]["run_after"].replace("Z", "+00:00"))
    print(max(0, int((due - datetime.now(timezone.utc)).total_seconds()) + 30))


if __name__ == "__main__":
    main()
