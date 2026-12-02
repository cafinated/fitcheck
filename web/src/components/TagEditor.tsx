"use client";
import Link from "next/link";
import { useMemo, useState } from "react";

type T = { id: number; kind: string; name: string; source?: string; confidence?: number | null };
const ORDER = ["garment", "color", "pattern", "fabric", "fit", "sleeve", "neckline", "length", "accessory", "occasion", "season", "style", "vibe", "palette", "gender"];

export default function TagEditor({ imageId, present, allTags }: { imageId: string; present: T[]; allTags: T[] }) {
  const [tags, setTags] = useState(present);
  const [adding, setAdding] = useState("");
  const grouped = useMemo(() => {
    const m: Record<string, T[]> = {};
    for (const t of tags) (m[t.kind] ??= []).push(t);
    return ORDER.filter((k) => m[k]).map((k) => [k, m[k]] as const);
  }, [tags]);

  async function call(tag_id: number, action: "add" | "remove") {
    await fetch("/api/tags", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ image_id: imageId, tag_id, action }) });
  }
  async function remove(t: T) { setTags(tags.filter((x) => x.id !== t.id)); await call(t.id, "remove"); }
  async function add() {
    const t = allTags.find((x) => `${x.kind}: ${x.name}` === adding);
    if (!t || tags.some((x) => x.id === t.id)) return;
    setTags([...tags, { ...t, source: "manual", confidence: 1 }]);
    setAdding("");
    await call(t.id, "add");
  }

  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold uppercase tracking-wide text-stone-500">Tags</h2>
      {grouped.map(([kind, list]) => (
        <div key={kind}>
          <p className="mb-1 text-xs capitalize text-stone-500">{kind}</p>
          <div className="flex flex-wrap gap-1.5">
            {list.map((t) => (
              <span key={t.id} className="chip !py-0.5 !text-xs" title={t.source === "manual" ? "added by you" : `${t.source}, ${Math.round((t.confidence ?? 0) * 100)}% sure`}>
                <Link href={`/?q=${encodeURIComponent(t.name)}`}>{t.name}</Link>
                <button aria-label={`Remove ${t.name}`} className="text-stone-400 hover:text-red-600" onClick={() => remove(t)}>×</button>
              </span>
            ))}
          </div>
        </div>
      ))}
      <div className="flex gap-2">
        <input list="all-tags" className="input !py-2 !text-sm" placeholder="Add a tag…" value={adding} onChange={(e) => setAdding(e.target.value)} />
        <datalist id="all-tags">{allTags.map((t) => <option key={t.id} value={`${t.kind}: ${t.name}`} />)}</datalist>
        <button className="btn-ghost" onClick={add}>Add</button>
      </div>
    </section>
  );
}
