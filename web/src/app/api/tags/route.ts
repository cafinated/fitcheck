import { NextResponse, type NextRequest } from "next/server";
import { supabaseServer } from "@/lib/supabase/server";

/** Manual tag edits. Manual tags are never overwritten by a re-tag. */
export async function POST(req: NextRequest) {
  const { image_id, tag_id, action } = (await req.json()) as { image_id: string; tag_id: number; action: "add" | "remove" };
  const sb = await supabaseServer();
  if (action === "remove") {
    const { error } = await sb.from("image_tags").delete().eq("image_id", image_id).eq("tag_id", tag_id);
    if (error) return NextResponse.json({ error: error.message }, { status: 500 });
    // Remember the removal so a re-tag doesn't bring it back.
    await sb.from("image_tags").insert({ image_id, tag_id, source: "manual", confidence: 0 });
    return NextResponse.json({ ok: true });
  }
  const { error } = await sb.from("image_tags").upsert({ image_id, tag_id, source: "manual", confidence: 1 }, { onConflict: "image_id,tag_id" });
  if (error) return NextResponse.json({ error: error.message }, { status: 500 });
  return NextResponse.json({ ok: true });
}
