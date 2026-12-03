"use client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { Hit, Influencer, Tag } from "@/lib/types";

type Inf = Influencer & { avatar_url: string | null };
const KIND_LABEL: Record<string, string> = {
  occasion: "Occasion", season: "Season", style: "Style", vibe: "Vibe", palette: "Palette",
};
const EXAMPLES = ["red t-shirt", "black blazer with jeans", "saree for diwali", "haldi outfit", "white sneakers", "halloween costume", "oversized denim jacket", "floral midi dress"];

export default function SearchView({ influencers, filterTags, initialQ = "" }: { influencers: Inf[]; filterTags: Tag[]; initialQ?: string }) {
  const [q, setQ] = useState(initialQ);
  const [submitted, setSubmitted] = useState(initialQ);
  const [infSel, setInfSel] = useState<string[]>([]);
  const [gender, setGender] = useState<"" | "men" | "women">("");
  const [tagSel, setTagSel] = useState<number[]>([]);
  const [hits, setHits] = useState<Hit[]>([]);
  const [page, setPage] = useState(0);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [openKind, setOpenKind] = useState<string | null>(null);

  const byKind = useMemo(() => {
    const m: Record<string, Tag[]> = {};
    for (const t of filterTags) (m[t.kind] ??= []).push(t);
    return m;
  }, [filterTags]);

  const run = useCallback(async (pageNo: number) => {
    setLoading(true);
    const sp = new URLSearchParams();
    if (submitted) sp.set("q", submitted);
    infSel.forEach((i) => sp.append("inf", i));
    if (gender) sp.set("gender", gender);
    tagSel.forEach((t) => sp.append("tag", String(t)));
    sp.set("page", String(pageNo));
    const res = await fetch(`/api/search?${sp}`);
    const json = await res.json();
    setLoading(false);
    if (!res.ok) { setNote(json.error ?? "Search failed"); return; }
    setHits((prev) => (pageNo === 0 ? json.hits : [...prev, ...json.hits]));
    setMore(json.hits.length === json.pageSize);
    const p = json.parsed;
    if (p?.fallback) setNote("No exact match for every word, so these are the closest looks.");
    else if (p?.matched?.length) setNote("Matched: " + p.matched.map((m: { name: string }) => m.name).join(" · ") + (p.rest ? ` (and "${p.rest}" by look)` : ""));
    else setNote(null);
  }, [submitted, infSel, tagSel, gender]);

  useEffect(() => { setPage(0); run(0); }, [run]);

  const toggle = <T,>(arr: T[], v: T) => (arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);

  return (
    <div className="space-y-5">
      <form onSubmit={(e) => { e.preventDefault(); setSubmitted(q.trim()); }} className="flex gap-2">
        <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder='Try "red t-shirt", "lehenga for sangeet", or "@handle white sneakers"' />
        <button className="btn">Search</button>
      </form>

      {!submitted && (
        <div className="flex flex-wrap gap-2">
          {EXAMPLES.map((ex) => (
            <button key={ex} className="chip" onClick={() => { setQ(ex); setSubmitted(ex); }}>{ex}</button>
          ))}
        </div>
      )}

      {influencers.length > 0 && (
        <div className="flex gap-3 overflow-x-auto pb-1">
          {influencers.filter((i) => !gender || i.gender === gender).map((i) => {
            const on = infSel.includes(i.id);
            return (
              <button key={i.id} onClick={() => setInfSel(toggle(infSel, i.id))} className="flex w-16 shrink-0 flex-col items-center gap-1" title={i.display_name ?? i.handle}>
                <span className={`flex h-14 w-14 items-center justify-center overflow-hidden rounded-full border-2 bg-stone-200 text-xs ${on ? "border-stone-900" : "border-transparent"}`}>
                  {i.avatar_url ? <img src={i.avatar_url} alt="" className="h-full w-full object-cover" /> : i.handle.slice(0, 2)}
                </span>
                <span className={`w-full truncate text-center text-[11px] ${on ? "font-semibold" : "text-stone-600"}`}>{i.handle}</span>
              </button>
            );
          })}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex overflow-hidden rounded-full border border-stone-300 text-sm">
          {([["", "All"], ["men", "Men"], ["women", "Women"]] as const).map(([v, label]) => (
            <button key={v} className={`px-3 py-1 ${gender === v ? "bg-stone-900 text-white" : "bg-white text-stone-700"}`}
              onClick={() => { setGender(v); setInfSel(infSel.filter((id) => !v || influencers.find((i) => i.id === id)?.gender === v)); }}>{label}</button>
          ))}
        </div>
        {Object.keys(KIND_LABEL).filter((k) => byKind[k]).map((k) => {
          const n = byKind[k].filter((t) => tagSel.includes(t.id)).length;
          return (
            <button key={k} className={`chip ${openKind === k ? "chip-on" : ""}`} onClick={() => setOpenKind(openKind === k ? null : k)}>
              {KIND_LABEL[k]}{n ? ` · ${n}` : ""} ▾
            </button>
          );
        })}
        {(tagSel.length > 0 || infSel.length > 0 || gender) && (
          <button className="text-sm text-stone-500 underline" onClick={() => { setTagSel([]); setInfSel([]); setGender(""); }}>Clear filters</button>
        )}
      </div>
      {openKind && (
        <div className="flex flex-wrap gap-2 rounded-xl border border-stone-200 bg-white p-3">
          {byKind[openKind].map((t) => (
            <button key={t.id} className={`chip ${tagSel.includes(t.id) ? "chip-on" : ""}`} onClick={() => setTagSel(toggle(tagSel, t.id))}>{t.name}</button>
          ))}
        </div>
      )}

      {note && <p className="text-sm text-stone-500">{note}</p>}

      <ResultGrid hits={hits} />

      {!loading && hits.length === 0 && (
        <p className="py-16 text-center text-stone-500">
          {influencers.length ? "No looks match yet. Try fewer words or clear a filter." : <>No influencers yet. <Link className="underline" href="/influencers">Add one</Link> to get started.</>}
        </p>
      )}
      {more && (
        <div className="flex justify-center">
          <button className="btn-ghost" disabled={loading} onClick={() => { const p = page + 1; setPage(p); run(p); }}>{loading ? "Loading…" : "Load more"}</button>
        </div>
      )}
    </div>
  );
}

export function ResultGrid({ hits }: { hits: Hit[] }) {
  return (
    <div className="columns-2 gap-3 sm:columns-3 lg:columns-4 xl:columns-5">
      {hits.map((h) => (
        <Link key={h.image_id + (h.garment_id ?? "")} href={`/look/${h.image_id}${h.garment_id ? `?g=${h.garment_id}` : ""}`} className="group relative mb-3 block break-inside-avoid overflow-hidden rounded-xl bg-stone-200">
          {h.thumb_url && <img src={h.thumb_url} alt="" loading="lazy" className="w-full" style={h.width && h.height ? { aspectRatio: `${h.width}/${h.height}` } : undefined} />}
          {h.bbox && h.width && h.height && (
            <span className="pointer-events-none absolute rounded border-2 border-white/90 shadow-[0_0_0_1px_rgba(0,0,0,0.35)] opacity-0 transition group-hover:opacity-100"
              style={{ left: `${(h.bbox[0] / h.width) * 100}%`, top: `${(h.bbox[1] / h.height) * 100}%`, width: `${((h.bbox[2] - h.bbox[0]) / h.width) * 100}%`, height: `${((h.bbox[3] - h.bbox[1]) / h.height) * 100}%` }} />
          )}
          <span className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/60 to-transparent p-2 text-xs text-white opacity-0 transition group-hover:opacity-100">
            @{h.handle}{h.posted_at ? ` · ${new Date(h.posted_at).toLocaleDateString(undefined, { month: "short", year: "numeric" })}` : ""}
          </span>
        </Link>
      ))}
    </div>
  );
}
