import { supabaseServer } from "@/lib/supabase/server";
import { signPaths } from "@/lib/data";
import InfluencerManager from "@/components/InfluencerManager";
import type { Influencer } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function Influencers() {
  const sb = await supabaseServer();
  const { data: infs } = await sb.from("influencers").select("*").order("created_at", { ascending: false });
  const list = (infs ?? []) as Influencer[];
  // Photo counts per influencer
  const counts: Record<string, number> = {};
  await Promise.all(list.map(async (i) => {
    const { count } = await sb.from("images").select("id,posts!inner(influencer_id)", { count: "exact", head: true }).eq("posts.influencer_id", i.id);
    counts[i.id] = count ?? 0;
  }));
  const avatars = await signPaths(sb, list.map((i) => i.avatar_path ?? "").filter(Boolean));
  const { data: block } = await sb.from("settings").select("value").eq("key", "ig_blocked_until").maybeSingle();
  const blockedUntil = block?.value && new Date(block.value as string) > new Date() ? (block.value as string) : null;
  return (
    <InfluencerManager
      initial={list.map((i) => ({ ...i, avatar_url: i.avatar_path ? avatars[i.avatar_path] : null, photos: counts[i.id] ?? 0 }))}
      blockedUntil={blockedUntil}
    />
  );
}
