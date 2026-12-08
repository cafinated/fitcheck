export type Tag = { id: number; kind: string; name: string; synonyms: string[]; category: string | null };
export type Influencer = {
  id: string; platform: "instagram" | "pinterest" | "reddit" | "pexels" | "bluesky"; handle: string; display_name: string | null;
  avatar_path: string | null; status: string; post_limit: number; last_scraped_at: string | null;
  last_error: string | null; gender: "men" | "women" | null;
};
export type Hit = {
  image_id: string; post_id: string; influencer_id: string; handle: string; platform: string;
  thumb_path: string; storage_path: string; width: number | null; height: number | null;
  posted_at: string | null; score: number | null; garment_id: string | null; bbox: number[] | null;
  thumb_url?: string;
};
export type Clause = {
  subtype?: string; subtypes?: string[]; category?: string; color?: string; pattern?: string; fabric?: string;
};
