import { NextResponse, type NextRequest } from "next/server";
import { supabaseServer } from "@/lib/supabase/server";
import { allTags, embedQuery, withThumbs } from "@/lib/data";
import { parseQuery } from "@/lib/parse";
import type { Hit } from "@/lib/types";

const PAGE = 40;

export async function GET(req: NextRequest) {
  const sp = req.nextUrl.searchParams;
  const q = sp.get("q") ?? "";
  let influencers = sp.getAll("inf");
  const gender = sp.get("gender"); // men | women
  const extraTags = sp.getAll("tag").map(Number).filter(Boolean);
  const page = Number(sp.get("page") ?? 0);
  const mode = sp.get("mode"); // similar | same
  const ref = sp.get("ref");
  const sb = await supabaseServer();

  let hits: Hit[] = [];
  let parsed = null;
  if (mode === "similar" && ref) {
    const { data, error } = await sb.rpc("similar_images", { p_image_id: ref, p_limit: PAGE });
    if (error) return NextResponse.json({ error: error.message }, { status: 500 });
    hits = data as Hit[];
  } else if (mode === "same" && ref) {
    const { data, error } = await sb.rpc("same_item", { p_garment_id: ref, p_limit: PAGE });
    if (error) return NextResponse.json({ error: error.message }, { status: 500 });
    hits = data as Hit[];
  } else {
    const tags = await allTags(sb);
    // "@handle" or a bare handle in the query filters by that influencer.
    const { data: infRows } = await sb.from("influencers").select("id,handle,display_name,gender");
    let rest = ` ${q.toLowerCase()} `;
    const byInf: string[] = [];
    for (const r of infRows ?? []) {
      for (const name of [r.handle, r.display_name].filter(Boolean) as string[]) {
        const n = name.toLowerCase();
        for (const form of [`@${n}`, n]) {
          if (rest.includes(` ${form} `)) { byInf.push(r.id); rest = rest.replace(` ${form} `, " "); }
        }
      }
    }
    influencers.push(...byInf.filter((id) => !influencers.includes(id)));
    if (gender === "men" || gender === "women") {
      // Filter by the influencer's gender (set on the Influencers page), not the per-photo guess.
      const ids = (infRows ?? []).filter((r: { gender?: string | null }) => r.gender === gender).map((r) => r.id);
      influencers = influencers.length ? influencers.filter((id) => ids.includes(id)) : ids;
      if (!influencers.length) return NextResponse.json({ hits: [], parsed: null, pageSize: PAGE });
    }
    parsed = parseQuery(rest, tags);
    const words = rest.trim();
    const vec = words ? await embedQuery(sb, words) : null;
    const { data, error } = await sb.rpc("search_outfits", {
      query_vec: vec,
      p_clauses: parsed.clauses,
      p_influencers: influencers.length ? influencers : null,
      p_tags: [...new Set([...parsed.tagIds, ...extraTags])],
      p_limit: PAGE,
      p_offset: page * PAGE,
    });
    if (error) return NextResponse.json({ error: error.message }, { status: 500 });
    hits = data as Hit[];
    // Nothing matched exactly? Fall back to pure visual similarity on the words.
    if (!hits.length && vec && (parsed.clauses.length || parsed.tagIds.length)) {
      const res = await sb.rpc("search_outfits", {
        query_vec: vec, p_clauses: [], p_influencers: influencers.length ? influencers : null,
        p_tags: extraTags, p_limit: PAGE, p_offset: page * PAGE,
      });
      hits = (res.data ?? []) as Hit[];
      parsed = { ...parsed, fallback: true };
    }
  }
  return NextResponse.json({ hits: await withThumbs(sb, hits), parsed, pageSize: PAGE });
}
