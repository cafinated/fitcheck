import { NextResponse, type NextRequest } from "next/server";
import { supabaseServer } from "@/lib/supabase/server";

function normalise(input: string): { platform: "instagram" | "pinterest" | "reddit" | "pexels" | "bluesky"; handle: string } | null {
  const s = input.trim();
  if (!s) return null;
  const tag = s.match(/^#([A-Za-z0-9_]{2,64})$/);
  if (tag) return { platform: "bluesky", handle: tag[1].toLowerCase() };
  const px = s.match(/^pexels:\s*(.{2,80})$/i);
  if (px) return { platform: "pexels", handle: px[1].toLowerCase().split(/\s+/).join(" ") };
  const sub = s.match(/^\/?r\/([A-Za-z0-9_]{2,21})\/?$/);
  if (sub) return { platform: "reddit", handle: sub[1].toLowerCase() };
  try {
    if (s.startsWith("http")) {
      const u = new URL(s);
      const parts = u.pathname.split("/").filter(Boolean);
      if (u.hostname.includes("pinterest")) return { platform: "pinterest", handle: parts.slice(0, 2).join("/") };
      if (u.hostname === "bsky.app") return parts[0] === "profile" && parts[1] ? { platform: "bluesky", handle: parts[1].toLowerCase() } : null;
      if (u.hostname.includes("reddit")) return parts[0] === "r" && parts[1] ? { platform: "reddit", handle: parts[1].toLowerCase() } : null;
      if (u.hostname.includes("instagram")) return parts[0] ? { platform: "instagram", handle: parts[0].toLowerCase() } : null;
      return null;
    }
  } catch {
    return null;
  }
  if (s.includes("/")) return { platform: "pinterest", handle: s.replace(/^\/|\/$/g, "") };
  return { platform: "instagram", handle: s.replace(/^@/, "").toLowerCase() };
}

async function dispatch(platform: string) {
  const token = process.env.GITHUB_DISPATCH_TOKEN;
  const repo = process.env.GITHUB_REPO ?? "cafinated/fitcheck";
  if (!token) return false;
  const wf = platform === "pinterest" ? "scrape-pinterest.yml" : platform === "reddit" ? "scrape-reddit.yml" : platform === "pexels" || platform === "bluesky" ? "scrape-sources.yml" : "scrape-instagram.yml";
  const res = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/${wf}/dispatches`, {
    method: "POST",
    headers: { authorization: `Bearer ${token}`, accept: "application/vnd.github+json" },
    body: JSON.stringify({ ref: "main" }),
  });
  return res.ok;
}

export async function POST(req: NextRequest) {
  const body = (await req.json()) as { input?: string; post_limit?: number; action?: string; id?: string; gender?: string | null };
  const sb = await supabaseServer();
  const gender = body.gender === "men" || body.gender === "women" ? body.gender : null;

  if (body.action === "gender") {
    const { error } = await sb.from("influencers").update({ gender }).eq("id", body.id!);
    if (error) return NextResponse.json({ error: error.message }, { status: 500 });
    return NextResponse.json({ ok: true, saved: true });
  }

  if (body.action === "refresh" || body.action === "remove") {
    const { data: inf } = await sb.from("influencers").select("*").eq("id", body.id!).single();
    if (!inf) return NextResponse.json({ error: "not found" }, { status: 404 });
    if (body.action === "remove") {
      // Remove stored files first, then rows (posts/images cascade).
      const { data: imgs } = await sb.from("images").select("storage_path,thumb_path,posts!inner(influencer_id)").eq("posts.influencer_id", inf.id);
      const paths = (imgs ?? []).flatMap((i: { storage_path: string; thumb_path: string }) => [i.storage_path, i.thumb_path]);
      for (let i = 0; i < paths.length; i += 500) await sb.storage.from("outfits").remove(paths.slice(i, i + 500));
      await sb.from("influencers").delete().eq("id", inf.id);
      return NextResponse.json({ ok: true });
    }
    await sb.from("influencers").update({ status: "queued", last_error: null }).eq("id", inf.id);
    await sb.from("jobs").insert({ type: "scrape", payload: { influencer_id: inf.id, platform: inf.platform } });
    return NextResponse.json({ ok: true, started: await dispatch(inf.platform) });
  }

  const n = normalise(body.input ?? "");
  if (!n || !n.handle) return NextResponse.json({ error: "Paste an Instagram handle or URL, a Pinterest board URL, #hashtag (Bluesky), or pexels: search." }, { status: 400 });
  // For API sources, post_limit is the most new posts per run (they are visited every 6 hours).
  const limit = ["reddit", "pexels", "bluesky"].includes(n.platform) ? 20 : Math.min(Math.max(Number(body.post_limit) || 150, 10), 500);
  const { data: inf, error } = await sb
    .from("influencers")
    .upsert({ platform: n.platform, handle: n.handle, post_limit: limit, status: "queued", last_error: null, ...(gender ? { gender } : {}) }, { onConflict: "platform,handle" })
    .select()
    .single();
  if (error) return NextResponse.json({ error: error.message }, { status: 500 });
  await sb.from("jobs").insert({ type: "scrape", payload: { influencer_id: inf.id, platform: n.platform } });
  return NextResponse.json({ influencer: inf, started: await dispatch(n.platform) });
}
