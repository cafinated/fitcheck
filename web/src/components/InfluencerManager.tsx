"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { Influencer } from "@/lib/types";

type Row = Influencer & { avatar_url: string | null; posts: number; photos: number; tagged: number; looks: number };
const PREFIX: Record<string, string> = { instagram: "@", reddit: "r/", bluesky: "#", pexels: "Pexels: " };
const BADGE: Record<string, string> = {
  queued: "bg-stone-200 text-stone-700", scraping: "bg-amber-100 text-amber-800", tagging: "bg-sky-100 text-sky-800",
  ready: "bg-emerald-100 text-emerald-800", failed: "bg-red-100 text-red-700",
};
const HINT: Record<string, string> = {
  queued: "Waiting for the next scraper run (every 2 hours, or right away if instant start is set up)",
  scraping: "Downloading posts", tagging: "Tagging photos", ready: "Searchable", failed: "Something went wrong",
};

export default function InfluencerManager({ initial }: { initial: Row[] }) {
  const router = useRouter();
  const [input, setInput] = useState("");
  const [limit, setLimit] = useState(150);
  const [gender, setGender] = useState<"men" | "women">("men");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const working = initial.some((i) => ["queued", "scraping", "tagging"].includes(i.status));
  useEffect(() => {
    if (!working) return;
    const t = setInterval(() => router.refresh(), 15000);
    return () => clearInterval(t);
  }, [working, router]);

  async function post(body: object) {
    setBusy(true); setMsg(null);
    const res = await fetch("/api/influencers", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    const j = await res.json();
    setBusy(false);
    if (!res.ok) { setMsg(j.error ?? "Failed"); return false; }
    setMsg(j.saved ? "Saved." : j.started ? "Queued and started." : j.influencer || j.ok ? "Queued. It starts on the next scraper run." : null);
    router.refresh();
    return true;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Influencers</h1>
        <p className="text-sm text-stone-500">Instagram handles or profile links, Pinterest board links, Bluesky accounts (bsky.app/profile/…) and hashtags (#menswear) and Pexels searches (pexels: men street style).</p>
      </div>
      <form className="flex flex-col gap-2 sm:flex-row" onSubmit={async (e) => { e.preventDefault(); if (await post({ input, post_limit: limit, gender })) setInput(""); }}>
        <input className="input" placeholder="@handle, pinterest.com/user/board, #menswear, or pexels: men street style" value={input} onChange={(e) => setInput(e.target.value)} />
        <select className="input sm:!w-32" value={gender} onChange={(e) => setGender(e.target.value as "men" | "women")}>
          <option value="men">Men</option>
          <option value="women">Women</option>
        </select>
        <select className="input sm:!w-40" value={limit} onChange={(e) => setLimit(Number(e.target.value))}>
          {[50, 100, 150, 200, 300].map((n) => <option key={n} value={n}>{n} posts</option>)}
        </select>
        <button className="btn" disabled={busy || !input.trim()}>Add influencer</button>
      </form>
      {msg && <p className="text-sm text-stone-600">{msg}</p>}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {initial.map((i) => (
          <div key={i.id} className="flex gap-3 rounded-xl border border-stone-200 bg-white p-3">
            <span className="flex h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded-full bg-stone-200 text-xs">
              {i.avatar_url ? <img src={i.avatar_url} alt="" className="h-full w-full object-cover" /> : i.handle.slice(0, 2)}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <p className="truncate font-medium">{i.platform === "bluesky" && i.handle.includes(".") ? "@" : PREFIX[i.platform] ?? ""}{i.handle}</p>
                <span className={`rounded-full px-2 py-0.5 text-[11px] ${BADGE[i.status]}`} title={HINT[i.status]}>{i.status}</span>
              </div>
              <Progress row={i} />
              <p className="mt-1 text-xs text-stone-500">
                {i.posts} posts · {i.photos} photos · {i.looks} outfit looks
                {i.last_scraped_at ? ` · updated ${new Date(i.last_scraped_at).toLocaleDateString()}` : ""}
              </p>
              {i.last_error && <p className="mt-1 text-xs text-red-600">{i.last_error}</p>}
              <div className="mt-2 flex gap-2">
                <button className="btn-ghost !px-2 !py-1 !text-xs" disabled={busy} onClick={() => post({ action: "refresh", id: i.id })}>Get new posts</button>
                <select className="btn-ghost !px-2 !py-1 !text-xs" disabled={busy} value={i.gender ?? ""} title="Who this influencer dresses as; used by the Men / Women filter"
                  onChange={(e) => post({ action: "gender", id: i.id, gender: e.target.value || null })}>
                  <option value="">Gender?</option>
                  <option value="men">Men</option>
                  <option value="women">Women</option>
                </select>
                <button className="btn-ghost !px-2 !py-1 !text-xs" disabled={busy} onClick={() => { if (window.confirm(`Remove ${i.handle} and all their photos?`)) post({ action: "remove", id: i.id }); }}>Remove</button>
              </div>
            </div>
          </div>
        ))}
      </div>
      {!initial.length && <p className="text-stone-500">No influencers yet.</p>}
    </div>
  );
}

const STEPS = ["queued", "scraping", "tagging", "ready"];
function Progress({ row }: { row: Row }) {
  const step = STEPS.indexOf(row.status);
  const pct = row.photos ? Math.round((row.tagged / row.photos) * 100) : 0;
  const label =
    row.status === "queued" ? "Waiting to start" :
    row.status === "scraping" ? `Downloading posts… ${row.posts} so far` :
    row.status === "tagging" ? `Tagging ${row.tagged} of ${row.photos} photos (${pct}%)` :
    row.status === "ready" ? `Done: ${row.looks} searchable looks` : "Failed";
  return (
    <div className="mt-1.5">
      <div className="flex gap-1">
        {STEPS.map((s, n) => (
          <span key={s} className={`h-1.5 flex-1 rounded-full ${row.status === "failed" ? "bg-red-300" : n < step || row.status === "ready" ? "bg-emerald-500" : n === step ? "bg-amber-400" : "bg-stone-200"}`}>
            {s === "tagging" && row.status === "tagging" && <span className="block h-full rounded-full bg-emerald-500" style={{ width: `${pct}%` }} />}
          </span>
        ))}
      </div>
      <p className="mt-1 text-xs text-stone-600">{label}</p>
    </div>
  );
}
