"use client";
import { useState } from "react";

type G = { id: string; subtype: string | null; category: string; primary_color: string | null; bbox: number[] | null };

export default function LookImage({ src, width, height, garments, highlight }: { src: string; width: number; height: number; garments: G[]; highlight: string | null }) {
  const [hover, setHover] = useState<string | null>(highlight);
  return (
    <div className="relative mx-auto max-w-2xl overflow-hidden rounded-2xl bg-stone-200" style={{ aspectRatio: `${width}/${height}` }}>
      {src && <img src={src} alt="" className="h-full w-full object-cover" />}
      {garments.filter((g) => g.bbox).map((g) => {
        const [x0, y0, x1, y1] = g.bbox!;
        const on = hover === g.id;
        return (
          <button key={g.id} onMouseEnter={() => setHover(g.id)} onMouseLeave={() => setHover(highlight)}
            className={`absolute rounded-md border-2 transition ${on ? "border-white shadow-[0_0_0_1px_rgba(0,0,0,0.4)]" : "border-transparent hover:border-white/70"}`}
            style={{ left: `${(x0 / width) * 100}%`, top: `${(y0 / height) * 100}%`, width: `${((x1 - x0) / width) * 100}%`, height: `${((y1 - y0) / height) * 100}%` }}>
            {on && <span className="absolute -top-6 left-0 whitespace-nowrap rounded bg-black/75 px-2 py-0.5 text-xs text-white">{[g.primary_color, g.subtype ?? g.category].filter(Boolean).join(" ")}</span>}
          </button>
        );
      })}
    </div>
  );
}
