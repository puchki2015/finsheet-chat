# FinSheet Chat

RAG app for asking questions about multi-tab financial Excel workbooks.
Stack: React + TypeScript (Vite) · FastAPI · Supabase (Auth, Postgres + pgvector, Storage) · LangGraph/LangChain · OpenAI `gpt-4o-mini`.

**Status: Phases 1-3 implemented** (database + auth, Excel ingestion, workbook chat + history).

## What Phase 1 contains

| Area | What is there |
|---|---|
| `supabase/migrations/…_init.sql` | Tables `files`, `sheets`, `chunks`, `conversations`, `messages`; HNSW + GIN indexes; RLS; private `workbooks` storage bucket; `hybrid_search` RPC (vector + full-text, fused with Reciprocal Rank Fusion) |
| `supabase/tests/` | `rls_isolation.sql` (two-user isolation), `hybrid_search.sql` (fusion behaviour) |
| `backend/` | FastAPI app, Supabase JWT verification, Excel parsing/normalization, chunking and embeddings, Parquet storage, file APIs, hybrid retrieval chat, exact Parquet queries, conversation history |
| `frontend/` | Login, signup (+ optional Google), protected routes, workbook upload/status, file selection, chat with citations, recent conversation history |

### Access model (important)
- The browser can only **read** its own rows (and delete its own conversations). It cannot insert or update anything.
- The backend does all writes with the **service role key** (which bypasses RLS), so every backend query must filter by the `user_id` taken from the verified JWT. Never take a user id from a request body.
- Anon and service-role tokens are rejected by the backend; only signed-in end-user tokens pass.

## Setup

### 1. Supabase
1. Create a project at supabase.com.
2. Apply the migration: paste `supabase/migrations/20261125000000_init.sql` into **SQL Editor → Run** (or `supabase db push` with the CLI).
3. **Authentication → URL Configuration**: add `http://localhost:5173` to the redirect URLs.
4. Email confirmation is on by default; the signup form handles both modes. For quicker local testing you can disable it under **Authentication → Providers → Email**.
5. Collect: project URL, anon key, service role key. If **Project Settings → JWT Keys** still uses the legacy secret, copy that too.

### 2. Backend
```bash
cd backend
cp .env.example .env        # fill in SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, (SUPABASE_JWT_SECRET if legacy)
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload      # http://localhost:8000/docs
pytest
```

LangSmith tracing is optional. Set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in
`backend/.env`. Use `LANGSMITH_PROJECT=Finance-Analyzer` to send traces to a project with
that name, or set both `LANGSMITH_AGENT_ID` and `LANGSMITH_AGENT_ENVIRONMENT` to target an
agent environment. The backend wraps its existing OpenAI client, so prompts, chat completions,
and any supported embedding calls can be recorded without changing the chat flow. Restart the
backend after changing these values. Traced model inputs can contain workbook excerpts and user
questions, so only enable this for data approved to be sent to LangSmith.

### 3. Frontend
```bash
cd frontend
cp .env.example .env        # VITE_SUPABASE_URL, VITE_SUPABASE_ANON_KEY
npm install
npm run dev                 # http://localhost:5173
npm test && npm run typecheck
```

Or run both with `docker compose up --build` after creating the two `.env` files.

### 4. Database tests
```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f supabase/tests/rls_isolation.sql
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f supabase/tests/hybrid_search.sql
```
Use a throwaway database (or a Supabase local stack via `supabase start`). Both scripts roll back; they print `PASS: …` on success and raise `FAIL: …` otherwise.

## Phase 1 acceptance check
1. Sign up and sign in at `http://localhost:5173`; the dashboard shows **Backend: Connected** with your user id.
2. `curl localhost:8000/health/me` without a token returns `401` with `{"error": {"code": "missing_token", …}}`.
3. Sign up a second user; neither can read the other's rows (the RLS test automates this).

## Workbook chat
After uploading a workbook and waiting for its status to become `ready`, select it in the dashboard and ask a question. The backend uses `hybrid_search` for relevant passages and DuckDB over the selected workbook's Parquet sheets for exact numeric questions.

Authenticated API endpoints:
- `POST /api/chat/ask` with `{ "question": "What is the total revenue?", "file_ids": ["<ready-file-uuid>"] }`
- `GET /api/conversations` and `GET /api/conversations/{id}`
- `DELETE /api/conversations/{id}`

Run the local parser, chat service flow, auth, and frontend checks:
```bash
cd backend && pytest tests/test_security.py tests/test_excel_ingestion.py tests/test_chat_e2e.py
cd ../frontend && npm test && npm run typecheck && npm run build
```

## Known notes
- `hybrid_search` filters by `user_id` after the HNSW scan. This is fine at this scale; if recall drops with many users, upgrade pgvector to 0.8+ and enable iterative scans (`hnsw.iterative_scan`).
- Keyword search ORs the query terms (instead of AND) so natural-language questions still match; ranking is by `ts_rank_cd`.
- Embeddings are stored in `chunks.embedding vector(1536)` for `text-embedding-3-small`. Changing the model means changing the dimension.
