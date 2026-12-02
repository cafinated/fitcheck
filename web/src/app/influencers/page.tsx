import { supabaseServer } from "@/lib/supabase/server";
import { signPaths } from "@/lib/data";
import InfluencerManager from "@/components/InfluencerManager";
import InstagramLogin, { type IgStatus } from "@/components/InstagramLogin";
import type { Influencer } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function Influencers() {
  const sb = await supabaseServer();
  const { data: infs } = await sb.from("influencers").select("*").order("created_at", { ascending: false });
  const list = (infs ?? []) as Influencer[];
  const { data: prog } = await sb.rpc("influencer_progress");
  const counts: Record<string, { posts: number; photos: number; tagged: number; looks: number }> = {};
  for (const r of (prog ?? []) as { influencer_id: string; posts: number; photos: number; tagged: number; looks: number }[]) counts[r.influencer_id] = r;
  const avatars = await signPaths(sb, list.map((i) => i.avatar_path ?? "").filter(Boolean));
  const { data: st } = await sb.from("settings").select("value").eq("key", "ig_status").maybeSingle();
  return (
    <div className="space-y-6">
    <InstagramLogin status={(st?.value ?? null) as IgStatus} />
    <InfluencerManager
      initial={list.map((i) => ({ ...i, avatar_url: i.avatar_path ? avatars[i.avatar_path] : null, ...(counts[i.id] ?? { posts: 0, photos: 0, tagged: 0, looks: 0 }) }))}
    />
    </div>
  );
}
