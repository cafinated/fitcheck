import type { SupabaseClient } from "@supabase/supabase-js";
import type { Hit, Tag } from "./types";

export async function allTags(sb: SupabaseClient): Promise<Tag[]> {
  const out: Tag[] = [];
  for (let from = 0; ; from += 1000) {
    const { data, error } = await sb.from("tags").select("id,kind,name,synonyms,category").range(from, from + 999);
    if (error) throw error;
    out.push(...(data as Tag[]));
    if (!data || data.length < 1000) return out;
  }
}

export async function signPaths(sb: SupabaseClient, paths: string[], ttl = 3600): Promise<Record<string, string>> {
  const uniq = [...new Set(paths.filter(Boolean))];
  if (!uniq.length) return {};
  const { data } = await sb.storage.from("outfits").createSignedUrls(uniq, ttl);
  const map: Record<string, string> = {};
  for (const d of data ?? []) if (d.path && d.signedUrl) map[d.path] = d.signedUrl;
  return map;
}

export async function withThumbs(sb: SupabaseClient, hits: Hit[]): Promise<Hit[]> {
  const urls = await signPaths(sb, hits.map((h) => h.thumb_path));
  return hits.map((h) => ({ ...h, thumb_url: urls[h.thumb_path] }));
}

/** Text -> FashionCLIP vector, cached in query_cache so repeat searches skip Modal. */
export async function embedQuery(sb: SupabaseClient, q: string): Promise<string | null> {
  const key = q.trim().toLowerCase();
  if (!key) return null;
  const { data: cached } = await sb.from("query_cache").select("embedding").eq("query", key).maybeSingle();
  if (cached?.embedding) return cached.embedding as string;
  const base = process.env.MODAL_EMBED_URL;
  if (!base) return null;
  try {
    const res = await fetch(`${base.replace(/\/$/, "")}/embed_text`, {
      method: "POST",
      headers: { "content-type": "application/json", authorization: `Bearer ${process.env.FITCHECK_API_TOKEN}` },
      body: JSON.stringify({ q: key }),
      signal: AbortSignal.timeout(45000),
    });
    if (!res.ok) return null;
    const { embedding } = (await res.json()) as { embedding: number[] };
    const vec = `[${embedding.join(",")}]`;
    await sb.from("query_cache").upsert({ query: key, embedding: vec });
    return vec;
  } catch {
    return null;
  }
}
