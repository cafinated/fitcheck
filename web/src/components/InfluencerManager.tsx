"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { Influencer } from "@/lib/types";

type Row = Influencer & { avatar_url: string | null; photos: number };
const BADGE: Record<string, string> = {
  queued: "bg-stone-200 text-stone-700", scraping: "bg-amber-100 text-amber-800", tagging: "bg-sky-100 text-sky-800",
  ready: "bg-emerald-100 text-emerald-800", failed: "bg-red-100 text-red-700",
};
const HINT: Record<string, string> = {
  queued: "Waiting for the next scraper run (every 2 hours, or right away if instant start is set up)",
  scraping: "Downloading posts", tagging: "Tagging photos", ready: "Searchable", failed: "Something went wrong",
};

export default function InfluencerManager({ initial, blockedUntil }: { initial: Row[]; blockedUntil: string | null }) {
  const router = useRouter();
  const [input, setInput] = useState("");
  const [limit, setLimit] = useState(150);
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
    setMsg(j.started ? "Queued and started." : j.influencer || j.ok ? "Queued. It starts on the next scraper run." : null);
    router.refresh();
    return true;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Influencers</h1>
        <p className="text-sm text-stone-500">Instagram handles or profile links, and Pinterest board links.</p>
      </div>
      {blockedUntil && (
        <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          Instagram blocked the throwaway account. Scraping uses the backup viewer-site route until {new Date(blockedUntil).toLocaleString()}.
          To fix it sooner, refresh the account&apos;s session (see the README).
        </p>
      )}
      <form className="flex flex-col gap-2 sm:flex-row" onSubmit={async (e) => { e.preventDefault(); if (await post({ input, post_limit: limit })) setInput(""); }}>
        <input className="input" placeholder="@handle, instagram.com/handle, or pinterest.com/user/board" value={input} onChange={(e) => setInput(e.target.value)} />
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
                <p className="truncate font-medium">{i.platform === "instagram" ? "@" : ""}{i.handle}</p>
                <span className={`rounded-full px-2 py-0.5 text-[11px] ${BADGE[i.status]}`} title={HINT[i.status]}>{i.status}</span>
              </div>
              <p className="text-xs text-stone-500">
                {i.photos} photos · {i.platform}
                {i.last_scraped_at ? ` · updated ${new Date(i.last_scraped_at).toLocaleDateString()}` : ""}
              </p>
              {i.last_error && <p className="mt-1 text-xs text-red-600">{i.last_error}</p>}
              <div className="mt-2 flex gap-2">
                <button className="btn-ghost !px-2 !py-1 !text-xs" disabled={busy} onClick={() => post({ action: "refresh", id: i.id })}>Get new posts</button>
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
