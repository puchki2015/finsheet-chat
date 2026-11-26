-- Behavioural test for public.hybrid_search (semantic + keyword fused with RRF).
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f supabase/tests/hybrid_search.sql
-- Runs in a transaction that is rolled back. Requires the migration (and pgvector) to be installed.

begin;

create function pg_temp.unit_vec(i int) returns real[] language sql as $$
  select array_agg(case when g = i then 1.0 else 0.0 end order by g)::real[]
    from generate_series(1, 1536) g
$$;

insert into auth.users (id, email) values
  ('aaaaaaaa-0000-0000-0000-00000000000a', 'alice@example.test'),
  ('bbbbbbbb-0000-0000-0000-00000000000b', 'bob@example.test');

insert into public.files (id, user_id, filename, storage_path, status) values
  ('a1000000-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'one.xlsx', 'a/one.xlsx', 'ready'),
  ('a1000000-0000-0000-0000-000000000002', 'aaaaaaaa-0000-0000-0000-00000000000a', 'two.xlsx', 'a/two.xlsx', 'ready'),
  ('b1000000-0000-0000-0000-000000000001', 'bbbbbbbb-0000-0000-0000-00000000000b', 'bob.xlsx', 'b/bob.xlsx', 'ready');

-- Alice, file one: c1 matches both searches, c3 matches the keyword and is semantically second,
-- c2 / c4 match neither. Alice, file two: c5. Bob: b1 would be a perfect match for everything.
insert into public.chunks (id, file_id, user_id, sheet_name, chunk_type, content, embedding) values
  ('c1000000-0000-0000-0000-000000000001', 'a1000000-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'P&L',  'rows', 'revenue q1 total',            pg_temp.unit_vec(1)::vector(1536)),
  ('c1000000-0000-0000-0000-000000000002', 'a1000000-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'CF',   'rows', 'cash flow operating',         pg_temp.unit_vec(2)::vector(1536)),
  ('c1000000-0000-0000-0000-000000000003', 'a1000000-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'P&L',  'rows', 'revenue q2 total revenue',    pg_temp.unit_vec(3)::vector(1536)),
  ('c1000000-0000-0000-0000-000000000004', 'a1000000-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'HR',   'rows', 'unrelated headcount',         pg_temp.unit_vec(4)::vector(1536)),
  ('c1000000-0000-0000-0000-000000000005', 'a1000000-0000-0000-0000-000000000002', 'aaaaaaaa-0000-0000-0000-00000000000a', 'BS',   'rows', 'revenue deferred balance',    pg_temp.unit_vec(5)::vector(1536)),
  ('d1000000-0000-0000-0000-000000000001', 'b1000000-0000-0000-0000-000000000001', 'bbbbbbbb-0000-0000-0000-00000000000b', 'P&L',  'rows', 'revenue q1 total',            pg_temp.unit_vec(1)::vector(1536));

do $$
declare
  alice constant uuid := 'aaaaaaaa-0000-0000-0000-00000000000a';
  q_vec real[] := pg_temp.unit_vec(1);
  r record;
  n int;
  ids uuid[];
begin
  -- 1. Never returns another user's chunks, even for a perfect match.
  select count(*) into n
    from public.hybrid_search('revenue', q_vec::vector(1536), alice)
   where id = 'd1000000-0000-0000-0000-000000000001';
  if n <> 0 then raise exception 'FAIL: bob''s chunk leaked into alice''s results'; end if;

  -- 2. Chunks found by BOTH searches rank above chunks found by only one.
  select array_agg(id order by score desc) into ids
    from (select id, score from public.hybrid_search('revenue', q_vec::vector(1536), alice, null, 2)) t;
  if ids is null or array_length(ids, 1) <> 2
     or not (ids @> array['c1000000-0000-0000-0000-000000000001'::uuid,
                          'c1000000-0000-0000-0000-000000000003'::uuid]) then
    raise exception 'FAIL: expected c1 and c3 as top 2, got %', ids;
  end if;

  -- 3. Rank columns: keyword rank is null for non-matching text, semantic rank for the best vector is 1.
  select * into r from public.hybrid_search('revenue', q_vec::vector(1536), alice)
   where id = 'c1000000-0000-0000-0000-000000000001';
  if r.semantic_rank <> 1 or r.keyword_rank is null then
    raise exception 'FAIL: c1 ranks wrong (semantic %, keyword %)', r.semantic_rank, r.keyword_rank;
  end if;

  select * into r from public.hybrid_search('revenue', q_vec::vector(1536), alice)
   where id = 'c1000000-0000-0000-0000-000000000004';
  if r.keyword_rank is not null then
    raise exception 'FAIL: c4 should not match the keyword search';
  end if;

  -- 4. RRF arithmetic for a chunk that matched both: 1/(60+s) + 1/(60+k).
  select * into r from public.hybrid_search('revenue', q_vec::vector(1536), alice)
   where id = 'c1000000-0000-0000-0000-000000000001';
  if abs(r.score - (1.0 / (60 + r.semantic_rank) + 1.0 / (60 + r.keyword_rank))) > 1e-9 then
    raise exception 'FAIL: RRF score % does not match its ranks', r.score;
  end if;

  -- 5. File filter restricts results.
  select count(*) into n
    from public.hybrid_search('revenue', q_vec::vector(1536), alice,
                              array['a1000000-0000-0000-0000-000000000002'::uuid])
   where file_id <> 'a1000000-0000-0000-0000-000000000002';
  if n <> 0 then raise exception 'FAIL: file filter ignored'; end if;

  -- 6. Stop-word-only / empty text falls back to semantic-only without erroring.
  select count(*) into n from public.hybrid_search('the', q_vec::vector(1536), alice);
  if n = 0 then raise exception 'FAIL: semantic-only fallback returned nothing'; end if;
  select count(*) into n from public.hybrid_search('', q_vec::vector(1536), alice);
  if n = 0 then raise exception 'FAIL: empty query text returned nothing'; end if;

  -- 7. match_count is honoured.
  select count(*) into n from public.hybrid_search('revenue', q_vec::vector(1536), alice, null, 1);
  if n <> 1 then raise exception 'FAIL: match_count ignored (got %)', n; end if;

  -- 8. Natural-language questions work because keyword terms are OR-ed, not AND-ed.
  select count(*) into n
    from public.hybrid_search('what was the revenue for q2 in the cash flow', q_vec::vector(1536), alice)
   where keyword_rank is not null;
  if n < 2 then raise exception 'FAIL: OR semantics not applied (keyword hits: %)', n; end if;

  raise notice 'PASS: hybrid_search behaviour';
end
$$;

rollback;
