-- Two-user isolation test for the Phase 1 migration.
-- Run against a database that already has the migration applied:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f supabase/tests/rls_isolation.sql
-- Everything happens inside a transaction that is rolled back, so no data is left behind.

begin;

-- Two users, each with one file, chunk, conversation and message (created as the table owner).
insert into auth.users (id, email) values
  ('aaaaaaaa-0000-0000-0000-00000000000a', 'alice@example.test'),
  ('bbbbbbbb-0000-0000-0000-00000000000b', 'bob@example.test');

insert into public.files (id, user_id, filename, storage_path, status) values
  ('a1000000-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'alice.xlsx', 'a/alice.xlsx', 'ready'),
  ('b1000000-0000-0000-0000-000000000001', 'bbbbbbbb-0000-0000-0000-00000000000b', 'bob.xlsx',   'b/bob.xlsx',   'ready');

insert into public.chunks (file_id, user_id, sheet_name, chunk_type, content) values
  ('a1000000-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'P&L', 'rows', 'Alice revenue 100'),
  ('b1000000-0000-0000-0000-000000000001', 'bbbbbbbb-0000-0000-0000-00000000000b', 'P&L', 'rows', 'Bob revenue 200');

insert into public.conversations (id, user_id, title) values
  ('a2000000-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'Alice chat'),
  ('b2000000-0000-0000-0000-000000000001', 'bbbbbbbb-0000-0000-0000-00000000000b', 'Bob chat');

insert into public.messages (conversation_id, user_id, role, content) values
  ('a2000000-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'user', 'hi from alice'),
  ('b2000000-0000-0000-0000-000000000001', 'bbbbbbbb-0000-0000-0000-00000000000b', 'user', 'hi from bob');

-- ---------------------------------------------------------------------------
-- Act as Alice
-- ---------------------------------------------------------------------------
set local role authenticated;
select set_config('request.jwt.claim.sub', 'aaaaaaaa-0000-0000-0000-00000000000a', true);
select set_config('request.jwt.claims',
  '{"sub":"aaaaaaaa-0000-0000-0000-00000000000a","role":"authenticated"}', true);

do $$
declare n int;
begin
  -- Reads: only her own rows.
  select count(*) into n from public.files;
  if n <> 1 then raise exception 'FAIL: alice sees % files (expected 1)', n; end if;

  select count(*) into n from public.chunks;
  if n <> 1 then raise exception 'FAIL: alice sees % chunks (expected 1)', n; end if;

  select count(*) into n from public.conversations;
  if n <> 1 then raise exception 'FAIL: alice sees % conversations (expected 1)', n; end if;

  select count(*) into n from public.messages;
  if n <> 1 then raise exception 'FAIL: alice sees % messages (expected 1)', n; end if;

  select count(*) into n from public.files where user_id = 'bbbbbbbb-0000-0000-0000-00000000000b';
  if n <> 0 then raise exception 'FAIL: alice can read bob''s files'; end if;

  -- Writes: browser clients cannot insert or update anything.
  begin
    insert into public.files (user_id, filename, storage_path)
    values ('aaaaaaaa-0000-0000-0000-00000000000a', 'x.xlsx', 'a/x.xlsx');
    raise exception 'FAIL: alice could insert a file';
  exception when insufficient_privilege then null;
  end;

  begin
    insert into public.messages (conversation_id, user_id, role, content)
    values ('a2000000-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'user', 'forged');
    raise exception 'FAIL: alice could insert a message directly';
  exception when insufficient_privilege then null;
  end;

  begin
    update public.files set filename = 'hacked.xlsx';
    raise exception 'FAIL: alice could update files';
  exception when insufficient_privilege then null;
  end;

  -- Deleting: only her own conversation.
  delete from public.conversations where id = 'b2000000-0000-0000-0000-000000000001';
  get diagnostics n = row_count;
  if n <> 0 then raise exception 'FAIL: alice deleted bob''s conversation'; end if;

  delete from public.conversations where id = 'a2000000-0000-0000-0000-000000000001';
  get diagnostics n = row_count;
  if n <> 1 then raise exception 'FAIL: alice could not delete her own conversation'; end if;
end
$$;

reset role;

-- Bob's conversation must have survived Alice's delete attempt.
do $$
declare n int;
begin
  select count(*) into n from public.conversations where id = 'b2000000-0000-0000-0000-000000000001';
  if n <> 1 then raise exception 'FAIL: bob''s conversation was removed'; end if;
end
$$;

-- ---------------------------------------------------------------------------
-- Anonymous visitors see nothing
-- ---------------------------------------------------------------------------
set local role anon;
do $$
begin
  begin
    perform 1 from public.files;
    raise exception 'FAIL: anon could read files';
  exception when insufficient_privilege then null;
  end;
end
$$;
reset role;

-- ---------------------------------------------------------------------------
-- hybrid_search: Alice cannot search Bob's chunks (skipped when pgvector is absent)
-- ---------------------------------------------------------------------------
do $$
declare
  n int;
  v text;
begin
  if to_regprocedure('public.hybrid_search(text, vector, uuid, uuid[], int, int, int, float, float)') is null then
    raise notice 'SKIP: hybrid_search not installed';
    return;
  end if;

  v := '[' || array_to_string(array(select 0 from generate_series(1, 1536)), ',') || ']';

  perform set_config('request.jwt.claim.sub', 'aaaaaaaa-0000-0000-0000-00000000000a', true);
  execute 'set local role authenticated';

  begin
    execute format(
      'select count(*) from public.hybrid_search(%L, %L::vector, %L::uuid)',
      'revenue', v, 'bbbbbbbb-0000-0000-0000-00000000000b');
    raise exception 'FAIL: alice could call hybrid_search for bob';
  exception when insufficient_privilege then null;
  end;

  execute format(
    'select count(*) from public.hybrid_search(%L, %L::vector, %L::uuid)',
    'revenue', v, 'aaaaaaaa-0000-0000-0000-00000000000a') into n;
  if n > 1 then raise exception 'FAIL: hybrid_search returned % rows for alice', n; end if;
end
$$;

do $$ begin raise notice 'PASS: RLS isolation checks'; end $$;

rollback;
