import { NextResponse, type NextRequest } from "next/server";
import { supabaseServer } from "@/lib/supabase/server";

/** Save a fresh Instagram login cookie pasted in the app, and retry waiting influencers. */
export async function POST(req: NextRequest) {
  const { sessionid, csrftoken } = (await req.json()) as { sessionid?: string; csrftoken?: string };
  const sid = decodeURIComponent((sessionid ?? "").trim().replace(/^sessionid=/, "").replace(/;.*$/, ""));
  if (!/^\d+:/.test(sid)) {
    return NextResponse.json({ error: "That doesn't look like a sessionid. It should start with numbers and a colon, e.g. 1234567890:AbCd..." }, { status: 400 });
  }
  const sb = await supabaseServer();
  const now = new Date().toISOString();
  const ops = await Promise.all([
    sb.from("settings").upsert({ key: "ig_cookie", value: { sessionid: sid, csrftoken: (csrftoken ?? "").trim() || null, saved_at: now } }),
    sb.from("settings").upsert({ key: "ig_status", value: { state: "pending", at: now } }),
    sb.from("settings").delete().eq("key", "ig_blocked_until"),
    sb.from("settings").delete().eq("key", "ig_session"),
    sb.from("jobs").update({ run_after: now }).eq("type", "scrape").eq("status", "queued").eq("payload->>platform", "instagram"),
  ]);
  const err = ops.find((o) => o.error)?.error;
  if (err) return NextResponse.json({ error: err.message }, { status: 500 });

  let started = false;
  if (process.env.GITHUB_DISPATCH_TOKEN) {
    const res = await fetch(`https://api.github.com/repos/${process.env.GITHUB_REPO ?? "cafinated/fitcheck"}/actions/workflows/scrape-instagram.yml/dispatches`, {
      method: "POST",
      headers: { authorization: `Bearer ${process.env.GITHUB_DISPATCH_TOKEN}`, accept: "application/vnd.github+json" },
      body: JSON.stringify({ ref: "main", inputs: { reset_block: true } }),
    });
    started = res.ok;
  }
  return NextResponse.json({ ok: true, started });
}
