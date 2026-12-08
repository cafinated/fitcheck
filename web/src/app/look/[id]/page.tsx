import Link from "next/link";
import { notFound } from "next/navigation";
import { supabaseServer } from "@/lib/supabase/server";
import { allTags, signPaths } from "@/lib/data";
import LookImage from "@/components/LookImage";
import TagEditor from "@/components/TagEditor";

export const dynamic = "force-dynamic";

type Garment = {
  id: string; category: string; subtype: string | null; primary_color: string | null;
  colors: { name: string; share: number }[]; pattern: string | null; fabric: string | null;
  attrs: Record<string, string>; bbox: number[] | null;
};

export default async function Look({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<{ g?: string }> }) {
  const { id } = await params;
  const { g } = await searchParams;
  const sb = await supabaseServer();
  const { data: img } = await sb
    .from("images")
    .select("id,storage_path,width,height,source,frame_ts,is_outfit,posts(id,url,caption,posted_at,like_count,influencers(handle,platform,display_name))")
    .eq("id", id)
    .single();
  if (!img) notFound();
  const [{ data: garments }, { data: itags }, tags] = await Promise.all([
    sb.from("garments").select("id,category,subtype,primary_color,colors,pattern,fabric,attrs,bbox").eq("image_id", id),
    sb.from("image_tags").select("tag_id,garment_id,confidence,source").eq("image_id", id).gt("confidence", 0),
    allTags(sb),
  ]);
  const urls = await signPaths(sb, [img.storage_path]);
  const post = img.posts as unknown as { url: string | null; caption: string | null; posted_at: string | null; influencers: { handle: string; platform: string; display_name: string | null } };
  const tagById = new Map(tags.map((t) => [t.id, t]));
  const present = (itags ?? []).map((t) => ({ ...t, tag: tagById.get(t.tag_id)! })).filter((t) => t.tag);
  const gs = (garments ?? []) as Garment[];

  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_380px]">
      <div>
        <LookImage src={urls[img.storage_path]} width={img.width ?? 1080} height={img.height ?? 1350} garments={gs} highlight={g ?? null} />
      </div>
      <aside className="space-y-6">
        <div>
          <p className="text-lg font-semibold">{({ reddit: "r/", bluesky: "#", pexels: "Pexels: " } as Record<string, string>)[post.influencers.platform] ?? "@"}{post.influencers.handle}</p>
          <p className="text-sm text-stone-500">
            {post.influencers.platform}
            {post.posted_at ? ` · ${new Date(post.posted_at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}` : ""}
            {img.source === "video_frame" ? " · frame from a video" : ""}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {post.url && <a className="btn-ghost" href={post.url} target="_blank" rel="noreferrer">Open original</a>}
            <Link className="btn-ghost" href={`/similar?mode=similar&ref=${id}`}>More like this</Link>
          </div>
        </div>

        <section className="space-y-3">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-stone-500">Pieces</h2>
          {gs.length === 0 && <p className="text-sm text-stone-500">No pieces detected.</p>}
          {gs.map((gm) => (
            <div key={gm.id} className={`rounded-xl border bg-white p-3 ${gm.id === g ? "border-stone-900" : "border-stone-200"}`}>
              <div className="flex items-center justify-between gap-2">
                <p className="font-medium capitalize">{[gm.primary_color, gm.subtype ?? gm.category].filter(Boolean).join(" ")}</p>
                <Link className="text-xs underline" href={`/similar?mode=same&ref=${gm.id}`}>Same item, others</Link>
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5 text-xs text-stone-600">
                {gm.colors?.map((c) => <span key={c.name} className="chip !px-2 !py-0.5 !text-xs">{c.name} {Math.round(c.share * 100)}%</span>)}
                {[gm.pattern, gm.fabric, gm.attrs?.fit, gm.attrs?.sleeve, gm.attrs?.neckline, gm.attrs?.length].filter(Boolean).map((a) => (
                  <Link key={a} href={`/?q=${encodeURIComponent(`${a} ${gm.subtype ?? ""}`.trim())}`} className="chip !px-2 !py-0.5 !text-xs">{a}</Link>
                ))}
              </div>
            </div>
          ))}
        </section>

        <TagEditor imageId={id} present={present.map((t) => ({ id: t.tag.id, kind: t.tag.kind, name: t.tag.name, source: t.source, confidence: t.confidence }))} allTags={tags.map((t) => ({ id: t.id, kind: t.kind, name: t.name }))} />

        {post.caption && <p className="whitespace-pre-line text-sm text-stone-600">{post.caption.slice(0, 600)}</p>}
      </aside>
    </div>
  );
}
