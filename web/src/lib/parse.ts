import type { Clause, Tag } from "./types";

/** Words that mean a whole category rather than one garment type. */
const CATEGORY_WORDS: Record<string, string> = {
  top: "top", tops: "top", bottom: "bottom", bottoms: "bottom", outerwear: "outerwear",
  footwear: "shoes", bags: "bag", bag: "bag", hat: "hat", hats: "hat", dress: "dress", dresses: "dress",
  ethnic: "indian", "indian wear": "indian", "ethnic wear": "indian",
};
const CLAUSE_KINDS = new Set(["color", "pattern", "fabric"]);
const STOP = new Set(["a", "an", "the", "with", "and", "in", "for", "of", "on", "outfit", "outfits", "look", "looks", "styled", "style", "wearing", "how", "to", "wear", "ideas"]);

export type Parsed = {
  clauses: Clause[];
  tagIds: number[];
  matched: { kind: string; name: string }[];
  rest: string;
};

type Phrase = { text: string; kind: string; name: string; generic?: string[] };

function norm(s: string) {
  return s.toLowerCase().replace(/[’']/g, "'").replace(/[^a-z0-9#' -]+/g, " ").replace(/\s+/g, " ").trim();
}

function buildPhrases(tags: Tag[]): Phrase[] {
  const out: Phrase[] = [];
  const garments = tags.filter((t) => t.kind === "garment");
  for (const t of tags) {
    out.push({ text: norm(t.name), kind: t.kind, name: t.name });
    for (const s of t.synonyms ?? []) out.push({ text: norm(s.replace(/^#/, "")), kind: t.kind, name: t.name });
  }
  // Generic garment words: "jeans" -> every type ending in jeans, "boots" -> every boot, etc.
  const lastWords = new Set(garments.map((g) => norm(g.name).split(" ").pop()!));
  for (const w of lastWords) {
    const members = garments.filter((g) => norm(g.name).split(" ").pop() === w).map((g) => g.name);
    if (members.length > 1 || !out.some((p) => p.text === w)) {
      out.push({ text: w, kind: "garment", name: w, generic: members });
      if (!w.endsWith("s")) out.push({ text: w + "s", kind: "garment", name: w, generic: members });
    }
  }
  for (const [w, cat] of Object.entries(CATEGORY_WORDS)) out.push({ text: w, kind: "category", name: cat });
  // Longest phrases first so "light blue" beats "blue" and "denim jacket" beats "denim".
  return out.sort((a, b) => b.text.length - a.text.length);
}

export function parseQuery(q: string, tags: Tag[]): Parsed {
  const phrases = buildPhrases(tags);
  const byKindName = new Map(tags.map((t) => [`${t.kind}:${t.name}`, t.id]));
  let text = ` ${norm(q)} `;
  const hits: { pos: number; p: Phrase }[] = [];
  for (const p of phrases) {
    if (!p.text) continue;
    let idx = text.indexOf(` ${p.text} `);
    while (idx !== -1) {
      hits.push({ pos: idx, p });
      text = text.slice(0, idx + 1) + "\u0000".repeat(p.text.length) + text.slice(idx + 1 + p.text.length);
      idx = text.indexOf(` ${p.text} `);
    }
  }
  hits.sort((a, b) => a.pos - b.pos);
  const rest = text.replace(/\u0000+/g, " ").split(" ").filter((w) => w && !STOP.has(w)).join(" ");

  const clauses: Clause[] = [];
  const tagIds = new Set<number>();
  const matched: Parsed["matched"] = [];
  let cur: Clause = {};
  const push = () => { if (Object.keys(cur).length) clauses.push(cur); cur = {}; };

  for (const { p } of hits) {
    matched.push({ kind: p.kind, name: p.name });
    if (p.kind === "garment") {
      if (p.generic) cur.subtypes = p.generic; else cur.subtype = p.name;
      push();
    } else if (p.kind === "category") {
      cur.category = p.name;
      push();
    } else if (CLAUSE_KINDS.has(p.kind)) {
      const key = p.kind as "color" | "pattern" | "fabric";
      if (cur[key]) push();
      cur[key] = p.name;
    } else {
      const id = byKindName.get(`${p.kind}:${p.name}`);
      if (id) tagIds.add(id);
    }
  }
  push();
  return { clauses, tagIds: [...tagIds], matched, rest };
}
