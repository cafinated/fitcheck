-- Fitcheck database schema (already applied to the Supabase project "fitcheck").
-- Kept here for reference and to rebuild the project from scratch.

create extension if not exists vector with schema extensions;

create table public.owners (user_id uuid primary key references auth.users(id) on delete cascade);
create or replace function public.is_owner() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.owners where user_id = auth.uid());
$$;

create table public.influencers (
  id uuid primary key default gen_random_uuid(),
  platform text not null check (platform in ('instagram','pinterest','reddit','pexels','bluesky')),
  handle text not null,
  display_name text, avatar_path text,
  gender text check (gender in ('men','women')),  -- drives the Men / Women filter
  status text not null default 'queued' check (status in ('queued','scraping','tagging','ready','failed')),
  post_limit int not null default 150,
  last_scraped_at timestamptz, last_error text,
  created_at timestamptz not null default now(),
  unique (platform, handle)
);
create table public.posts (
  id uuid primary key default gen_random_uuid(),
  influencer_id uuid not null references public.influencers(id) on delete cascade,
  platform_post_id text not null unique,
  url text, caption text, hashtags text[] not null default '{}',
  posted_at timestamptz, like_count int, is_video boolean not null default false,
  created_at timestamptz not null default now()
);
create index posts_influencer_posted on public.posts (influencer_id, posted_at desc);
create index posts_hashtags on public.posts using gin (hashtags);
create table public.images (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references public.posts(id) on delete cascade,
  idx int not null default 0,
  source text not null default 'photo' check (source in ('photo','video_frame')),
  frame_ts real, storage_path text not null, thumb_path text not null,
  width int, height int, phash text,
  is_outfit boolean, outfit_score real, tagged_at timestamptz, model_version text,
  embedding extensions.halfvec(512),
  created_at timestamptz not null default now(),
  unique (post_id, idx)
);
create index images_untagged on public.images (created_at) where tagged_at is null;
create index images_embedding on public.images using hnsw (embedding extensions.halfvec_cosine_ops);
create table public.garments (
  id uuid primary key default gen_random_uuid(),
  image_id uuid not null references public.images(id) on delete cascade,
  category text not null, subtype text, primary_color text, colors jsonb not null default '[]',
  pattern text, fabric text, attrs jsonb not null default '{}',
  bbox int[], mask_area real, confidence real,
  embedding extensions.halfvec(512)
);
create index garments_image on public.garments (image_id);
create index garments_category on public.garments (category);
create index garments_subtype_color on public.garments (subtype, primary_color);
create index garments_embedding on public.garments using hnsw (embedding extensions.halfvec_cosine_ops);
create table public.tags (
  id serial primary key,
  kind text not null check (kind in ('garment','accessory','color','pattern','fabric','fit','sleeve','neckline',
    'length','occasion','season','style','vibe','palette','gender')),
  name text not null, synonyms text[] not null default '{}', prompt text, category text,
  unique (kind, name)
);
create table public.image_tags (
  image_id uuid not null references public.images(id) on delete cascade,
  tag_id int not null references public.tags(id) on delete cascade,
  garment_id uuid references public.garments(id) on delete cascade,
  confidence real,   -- 0 = removed by you (kept so a re-tag doesn't bring it back)
  source text not null default 'model' check (source in ('model','hashtag','date','manual')),
  primary key (image_id, tag_id)
);
create index image_tags_tag on public.image_tags (tag_id);
create table public.jobs (
  id bigserial primary key,
  type text not null check (type in ('scrape','tag','refresh')),
  payload jsonb not null default '{}',
  status text not null default 'queued' check (status in ('queued','running','done','failed')),
  attempts int not null default 0, error text,
  run_after timestamptz not null default now(),
  created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create index jobs_queue on public.jobs (type, status, run_after);
create table public.settings (key text primary key, value jsonb not null);
create table public.boards (id uuid primary key default gen_random_uuid(), name text not null, created_at timestamptz not null default now());
create table public.board_items (
  board_id uuid not null references public.boards(id) on delete cascade,
  image_id uuid not null references public.images(id) on delete cascade,
  added_at timestamptz not null default now(), primary key (board_id, image_id)
);
create table public.query_cache (query text primary key, embedding extensions.halfvec(512) not null, created_at timestamptz not null default now());

-- Row Level Security: only the owner (first account to sign in) sees anything. Workers use the service role.
do $$ declare t text; begin
  foreach t in array array['influencers','posts','images','garments','tags','image_tags','jobs','settings','boards','board_items','query_cache'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('create policy owner_all on public.%I for all to authenticated using (public.is_owner()) with check (public.is_owner())', t);
  end loop;
end $$;
alter table public.owners enable row level security;
create policy owner_self on public.owners for select to authenticated using (user_id = auth.uid());

create or replace function public.claim_first_owner() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if not exists (select 1 from public.owners) then insert into public.owners(user_id) values (new.id); end if;
  return new;
end $$;
create trigger on_auth_user_created_owner after insert on auth.users for each row execute function public.claim_first_owner();

-- Storage
insert into storage.buckets (id, name, public) values ('outfits','outfits', false) on conflict (id) do nothing;
create policy outfits_owner_read on storage.objects for select to authenticated using (bucket_id = 'outfits' and public.is_owner());
alter publication supabase_realtime add table public.influencers;

-- Job queue
create or replace function public.claim_job_for(p_type text, p_platform text default null)
returns setof public.jobs language plpgsql security definer set search_path = public as $$
declare j public.jobs;
begin
  select * into j from public.jobs
   where type = p_type and status = 'queued' and run_after <= now()
     and (p_platform is null or payload->>'platform' = p_platform)
   order by created_at for update skip locked limit 1;
  if not found then return; end if;
  update public.jobs set status='running', attempts = attempts + 1, updated_at = now() where id = j.id returning * into j;
  return next j;
end $$;
create or replace function public.refresh_influencer_status() returns void
language sql security definer set search_path = public as $$
  update influencers f set status = 'ready' where f.status = 'tagging'
    and not exists (select 1 from images i join posts p on p.id = i.post_id where p.influencer_id = f.id and i.tagged_at is null);
$$;
revoke execute on function public.claim_job_for(text, text) from public, anon, authenticated;
revoke execute on function public.refresh_influencer_status() from public, anon, authenticated;
revoke execute on function public.claim_first_owner() from public, anon, authenticated;
revoke execute on function public.is_owner() from public, anon;

-- Search
create or replace function public.garment_matches(g public.garments, c jsonb)
returns boolean language sql immutable as $$
  select (c->>'subtype' is null or g.subtype = c->>'subtype' or g.category = c->>'subtype')
     and (not (c ? 'subtypes') or g.subtype = any(array(select jsonb_array_elements_text(c->'subtypes'))))
     and (c->>'category' is null or g.category = c->>'category')
     and (c->>'color' is null or g.primary_color = c->>'color'
          or exists (select 1 from jsonb_array_elements(g.colors) x where x->>'name' = c->>'color' and (x->>'share')::real >= 0.25))
     and (c->>'pattern' is null or g.pattern = c->>'pattern')
     and (c->>'fabric' is null or g.fabric = c->>'fabric');
$$;
-- search_outfits(query_vec, p_clauses, p_influencers, p_tags, p_limit, p_offset):
--   clauses = garments that must all appear in the image; tags = whole-look tags that must all be present;
--   ranked by how close the first clause's garment (or the whole image) is to the query text.
-- similar_images(p_image_id) and same_item(p_garment_id): nearest neighbours by embedding.
-- Full bodies are in the Supabase migrations "search_functions" and "search_ignore_removed_tags".

-- Migration "reddit_source" (Reddit subreddits are stored as influencers with platform = 'reddit'):
--   alter table public.influencers drop constraint influencers_platform_check;
--   alter table public.influencers add constraint influencers_platform_check
--     check (platform in ('instagram','pinterest','reddit'));
-- Migration "pexels_bluesky_sources":
--   alter table public.influencers drop constraint influencers_platform_check;
--   alter table public.influencers add constraint influencers_platform_check
--     check (platform in ('instagram','pinterest','reddit','pexels','bluesky'));
