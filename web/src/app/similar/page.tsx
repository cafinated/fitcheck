"use client";
import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ResultGrid } from "@/components/SearchView";
import type { Hit } from "@/lib/types";

function Similar() {
  const sp = useSearchParams();
  const mode = sp.get("mode");
  const ref = sp.get("ref");
  const [hits, setHits] = useState<Hit[] | null>(null);
  useEffect(() => {
    fetch(`/api/search?mode=${mode}&ref=${ref}`).then((r) => r.json()).then((j) => setHits(j.hits ?? []));
  }, [mode, ref]);
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">{mode === "same" ? "The same kind of piece, styled by others" : "More looks like this"}</h1>
      {hits === null ? <p className="text-stone-500">Loading…</p> : hits.length ? <ResultGrid hits={hits} /> : <p className="text-stone-500">Nothing similar yet.</p>}
    </div>
  );
}

export default function Page() {
  return <Suspense><Similar /></Suspense>;
}
