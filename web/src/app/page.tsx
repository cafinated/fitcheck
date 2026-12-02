import { supabaseServer } from "@/lib/supabase/server";
import { signPaths } from "@/lib/data";
import SearchView from "@/components/SearchView";
import type { Influencer, Tag } from "@/lib/types";

export const dynamic = "force-dynamic";

const FILTER_KINDS = ["occasion", "season", "style", "vibe", "palette", "gender"];

export default async function Home({ searchParams }: { searchParams: Promise<{ q?: string }> }) {
  const { q } = await searchParams;
  const sb = await supabaseServer();
  const [{ data: infs }, { data: tags }] = await Promise.all([
    sb.from("influencers").select("*").order("handle"),
    sb.from("tags").select("id,kind,name,synonyms,category").in("kind", FILTER_KINDS).order("name"),
  ]);
  const avatars = await signPaths(sb, (infs ?? []).map((i) => i.avatar_path).filter(Boolean));
  return (
    <SearchView
      influencers={((infs ?? []) as Influencer[]).map((i) => ({ ...i, avatar_url: i.avatar_path ? avatars[i.avatar_path] : null }))}
      filterTags={(tags ?? []) as Tag[]}
      initialQ={q ?? ""}
    />
  );
}
