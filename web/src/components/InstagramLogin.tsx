"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";

export type IgStatus = { state: "ok" | "needs_login" | "pending" | "rate_limited"; at: string; error?: string } | null;

export default function InstagramLogin({ status }: { status: IgStatus }) {
  const router = useRouter();
  const [open, setOpen] = useState(status?.state === "needs_login" || !status);
  const [sid, setSid] = useState("");
  const [csrf, setCsrf] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const tone = status?.state === "ok" ? "border-emerald-200 bg-emerald-50" : status?.state === "pending" || status?.state === "rate_limited" ? "border-sky-200 bg-sky-50" : "border-amber-300 bg-amber-50";
  const title =
    status?.state === "ok" ? "Instagram connected" :
    status?.state === "pending" ? "New login saved. It's used on the next scraper run." :
    status?.state === "rate_limited" ? "Instagram is slowing us down. The scraper retries on its own within 2 hours." :
    status?.state === "needs_login" ? "Instagram needs a fresh login" : "Connect the throwaway Instagram account";

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setMsg(null);
    const res = await fetch("/api/ig-login", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ sessionid: sid, csrftoken: csrf }) });
    const j = await res.json();
    setBusy(false);
    if (!res.ok) { setMsg(j.error); return; }
    setSid(""); setCsrf("");
    setMsg(j.started ? "Saved. Scraping again now." : "Saved. Waiting influencers retry on the next run (within 2 hours).");
    router.refresh();
  }

  return (
    <div className={`rounded-xl border p-4 ${tone}`}>
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="font-medium">{title}</p>
          {status?.at && <p className="text-xs text-stone-500">Last update {new Date(status.at).toLocaleString()}</p>}
        </div>
        <button className="btn-ghost !text-xs" onClick={() => setOpen(!open)}>{open ? "Hide" : "Paste a new login"}</button>
      </div>
      {open && (
        <form onSubmit={save} className="mt-3 space-y-2">
          <ol className="list-decimal space-y-1 pl-5 text-sm text-stone-700">
            <li>On a laptop, open instagram.com and log in as the throwaway account. Approve any &quot;Was this you?&quot; check.</li>
            <li>Press F12 → Application (Chrome) or Storage (Firefox) → Cookies → https://www.instagram.com.</li>
            <li>Copy the <b>sessionid</b> value (and <b>csrftoken</b> if you can) into the boxes below.</li>
            <li>Don&apos;t press Log out on that browser. Closing the tab or turning the laptop off is fine.</li>
          </ol>
          <input className="input !py-2 !text-sm" placeholder="sessionid, e.g. 1234567890%3AAbCd…" value={sid} onChange={(e) => setSid(e.target.value)} required />
          <input className="input !py-2 !text-sm" placeholder="csrftoken (optional)" value={csrf} onChange={(e) => setCsrf(e.target.value)} />
          <button className="btn" disabled={busy || !sid.trim()}>Save login</button>
          {msg && <p className="text-sm text-stone-700">{msg}</p>}
        </form>
      )}
    </div>
  );
}
