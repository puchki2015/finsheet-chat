-- FinSheet Chat: Phase 1 schema
-- Tables, indexes, Row Level Security, triggers, storage bucket and the hybrid_search RPC.
--
-- Access model
--   * Browser (anon key + user JWT): READ-ONLY on its own rows (plus deleting its own conversations).
--   * FastAPI backend (service role key): performs all writes and always filters by the user id it
--     verified from the JWT. The service role bypasses RLS, so those filters are mandatory.

set search_path = public, extensions;

create schema if not exists extensions;
create extension if not exists vector with schema extensions;

-- ---------------------------------------------------------------------------
-- Helpers
-- ---------------------------------------------------------------------------
create or replace function public.set_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- Tables
-- ---------------------------------------------------------------------------
create table public.files (
  id           uuid primary key default gen_random_uuid(),
  user_id      uuid not null references auth.users (id) on delete cascade,
  filename     text not null check (char_length(filename) between 1 and 255),
  storage_path text not null,
  size_bytes   bigint check (size_bytes >= 0),
  status       text not null default 'uploaded'
               check (status in ('uploaded', 'parsing', 'embedding', 'ready', 'failed')),
  error        text,
  sheet_count  int check (sheet_count >= 0),
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);

create table public.sheets (
  id           uuid primary key default gen_random_uuid(),
  file_id      uuid not null references public.files (id) on delete cascade,
  user_id      uuid not null references auth.users (id) on delete cascade,
  name         text not null,
  columns      jsonb,
  row_count    int check (row_count >= 0),
  parquet_path text,
  unique (file_id, name)
);

create table public.chunks (
  id         uuid primary key default gen_random_uuid(),
  file_id    uuid not null references public.files (id) on delete cascade,
  user_id    uuid not null references auth.users (id) on delete cascade,
  sheet_name text,
  chunk_type text not null check (chunk_type in ('summary', 'rows', 'glossary')),
  row_start  int,
  row_end    int,
  content    text not null,
  metadata   jsonb not null default '{}'::jsonb,
  embedding  vector(1536),
  fts        tsvector generated always as (to_tsvector('english', content)) stored
);

create table public.conversations (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid not null references auth.users (id) on delete cascade,
  title      text,
  file_ids   uuid[] not null default '{}',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.messages (
  id              uuid primary key default gen_random_uuid(),
  conversation_id uuid not null references public.conversations (id) on delete cascade,
  user_id         uuid not null references auth.users (id) on delete cascade,
  role            text not null check (role in ('user', 'assistant')),
  content         text not null,
  citations       jsonb,
  created_at      timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Indexes
-- ---------------------------------------------------------------------------
create index files_user_created_idx          on public.files (user_id, created_at desc);
create index sheets_file_idx                 on public.sheets (file_id);
create index sheets_user_idx                 on public.sheets (user_id);
create index chunks_user_file_idx            on public.chunks (user_id, file_id);
create index chunks_file_idx                 on public.chunks (file_id);
create index chunks_fts_idx                  on public.chunks using gin (fts);
create index chunks_embedding_idx            on public.chunks using hnsw (embedding vector_cosine_ops);
create index conversations_user_updated_idx  on public.conversations (user_id, updated_at desc);
create index messages_conversation_idx       on public.messages (conversation_id, created_at);
create index messages_user_idx               on public.messages (user_id);

-- ---------------------------------------------------------------------------
-- Triggers
-- ---------------------------------------------------------------------------
create trigger files_set_updated_at
  before update on public.files
  for each row execute function public.set_updated_at();

create trigger conversations_set_updated_at
  before update on public.conversations
  for each row execute function public.set_updated_at();

-- A new message moves its conversation to the top of the "recent conversations" list.
create or replace function public.touch_conversation()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  update public.conversations
     set updated_at = now()
   where id = new.conversation_id;
  return new;
end;
$$;

create trigger messages_touch_conversation
  after insert on public.messages
  for each row execute function public.touch_conversation();

-- ---------------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------------
alter table public.files         enable row level security;
alter table public.sheets        enable row level security;
alter table public.chunks        enable row level security;
alter table public.conversations enable row level security;
alter table public.messages      enable row level security;

-- Browser clients may only READ their own data. All writes go through the backend.
create policy files_select_own on public.files
  for select to authenticated using (user_id = (select auth.uid()));

create policy sheets_select_own on public.sheets
  for select to authenticated using (user_id = (select auth.uid()));

create policy chunks_select_own on public.chunks
  for select to authenticated using (user_id = (select auth.uid()));

create policy conversations_select_own on public.conversations
  for select to authenticated using (user_id = (select auth.uid()));

create policy conversations_delete_own on public.conversations
  for delete to authenticated using (user_id = (select auth.uid()));

create policy messages_select_own on public.messages
  for select to authenticated using (user_id = (select auth.uid()));

-- Table privileges: nothing for anon, read (and conversation delete) for signed-in users.
revoke all on public.files, public.sheets, public.chunks, public.conversations, public.messages
  from anon, authenticated;
grant select on public.files, public.sheets, public.chunks, public.messages to authenticated;
grant select, delete on public.conversations to authenticated;
grant all on public.files, public.sheets, public.chunks, public.conversations, public.messages
  to service_role;

-- ---------------------------------------------------------------------------
-- Storage: private bucket for the raw workbooks, objects live under "<user_id>/..."
-- ---------------------------------------------------------------------------
do $$
begin
  if to_regclass('storage.buckets') is not null then
    insert into storage.buckets (id, name, public, file_size_limit)
    values ('workbooks', 'workbooks', false, 26214400)  -- 25 MB
    on conflict (id) do nothing;

    execute $p$
      create policy workbooks_select_own on storage.objects
        for select to authenticated
        using (
          bucket_id = 'workbooks'
          and (storage.foldername(name))[1] = (select auth.uid())::text
        )
    $p$;
  end if;
end
$$;

-- ---------------------------------------------------------------------------
-- hybrid_search: dense (pgvector cosine) + keyword (full-text), fused with Reciprocal Rank Fusion
--   score = semantic_weight / (rrf_k + semantic_rank) + full_text_weight / (rrf_k + keyword_rank)
--
-- Keyword side: natural-language questions rarely contain only words that all appear in one
-- chunk, so the AND semantics of websearch_to_tsquery are relaxed to OR and ranked by ts_rank_cd.
-- SECURITY INVOKER: when called with a user JWT, RLS applies on top of the explicit user filter.
-- ---------------------------------------------------------------------------
create or replace function public.hybrid_search(
  query_text         text,
  query_embedding    vector(1536),
  match_user         uuid,
  match_files        uuid[] default null,
  match_count        int    default 8,
  candidate_count    int    default 30,
  rrf_k              int    default 60,
  semantic_weight    float  default 1.0,
  full_text_weight   float  default 1.0
)
returns table (
  id            uuid,
  file_id       uuid,
  sheet_name    text,
  chunk_type    text,
  row_start     int,
  row_end       int,
  content       text,
  metadata      jsonb,
  score         float,
  semantic_rank int,
  keyword_rank  int
)
language plpgsql
stable
security invoker
set search_path = public, extensions
as $$
#variable_conflict use_column
declare
  tsq tsquery;
begin
  -- A signed-in caller can only search their own chunks (service role has no auth.uid()).
  if auth.uid() is not null and auth.uid() <> match_user then
    raise exception 'match_user must equal the authenticated user' using errcode = '42501';
  end if;

  tsq := nullif(
           replace(websearch_to_tsquery('english', coalesce(query_text, ''))::text, ' & ', ' | '),
           ''
         )::tsquery;

  return query
  with semantic as (
    select c.id,
           row_number() over (order by c.embedding <=> query_embedding) as rank_ix
      from public.chunks c
     where c.user_id = match_user
       and c.embedding is not null
       and (match_files is null or c.file_id = any (match_files))
     order by c.embedding <=> query_embedding
     limit candidate_count
  ),
  keyword as (
    select c.id,
           row_number() over (order by ts_rank_cd(c.fts, tsq) desc, c.id) as rank_ix
      from public.chunks c
     where tsq is not null
       and c.user_id = match_user
       and c.fts @@ tsq
       and (match_files is null or c.file_id = any (match_files))
     order by ts_rank_cd(c.fts, tsq) desc, c.id
     limit candidate_count
  ),
  fused as (
    select coalesce(s.id, k.id) as chunk_id,
           s.rank_ix as s_rank,
           k.rank_ix as k_rank,
           coalesce(semantic_weight  / (rrf_k + s.rank_ix), 0.0)
         + coalesce(full_text_weight / (rrf_k + k.rank_ix), 0.0) as rrf_score
      from semantic s
      full outer join keyword k on s.id = k.id
  )
  select c.id, c.file_id, c.sheet_name, c.chunk_type, c.row_start, c.row_end,
         c.content, c.metadata,
         f.rrf_score::float,
         f.s_rank::int,
         f.k_rank::int
    from fused f
    join public.chunks c on c.id = f.chunk_id
   order by f.rrf_score desc, c.id
   limit match_count;
end;
$$;

revoke all on function public.hybrid_search(text, vector, uuid, uuid[], int, int, int, float, float)
  from public, anon;
grant execute on function public.hybrid_search(text, vector, uuid, uuid[], int, int, int, float, float)
  to authenticated, service_role;
