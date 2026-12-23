# Permission-aware multi-tenant RAG (open-source models)

> How it works, how it is built and the concepts behind it: see [ARCHITECTURE.md](ARCHITECTURE.md).

Every chunk carries access metadata. Retrieval is filtered by the caller's identity **before** anything reaches the LLM. An append-only, hash-chained audit log records what was retrieved, for whom.

Every model is open-weight:

| Part | Tool |
|---|---|
| LLM | **Groq free tier** serving `qwen/qwen3.8-27b` (when you add a key), otherwise local `qwen2.5:7b` via Ollama |
| Embeddings | `nomic-embed-text` via Ollama, local. On Vercel: `bge-small-en-v1.5`, built into the app |
| Vector store | Qdrant (embedded by default, or a Qdrant server via `PRAG_QDRANT_URL`) |
| Audit log | SQLite or PostgreSQL, hash-chained |
| Accounts, documents, conversations | SQLite (`storage/app.db`) or PostgreSQL |
| Backend | FastAPI |
| Frontend | React 19 + TypeScript + Vite + Tailwind CSS v4 (`web/`) |

## Quick start

1. Make sure the Ollama app is running. It's needed for embeddings even if you use Groq.
2. **Optional but recommended:** get a free Groq key (no credit card) at https://console.groq.com/keys and paste it into `.env`:
   ```
   GROQ_API_KEY=gsk_...
   ```
   Without a key, the app uses the local model, which takes about 20–30 seconds per answer on a 4 GB GPU. Groq usually answers in under a second. Free-tier limits for `qwen/qwen3.8-27b` are 8,000 tokens per minute and 1,000 requests per day. Each question uses about 1,000 tokens, so rapid bursts briefly wait on the automatic retry.
3. Double-click **`start.bat`**, or run `start.bat 8001` to use a different port.

On first run it creates `.venv`, builds the React UI, pulls the models it needs, and indexes `data/docs`. It then opens http://127.0.0.1:8000.

### LLM providers (`.env`)

| Setting | Effect |
|---|---|
| `GROQ_API_KEY=...` | Uses Groq. By default it picks the first available of `qwen/qwen3.8-27b`, `openai/gpt-oss-120b`, … (Groq retires models over time). Set `LLM_MODEL=...` to pin one. |
| `OPENROUTER_API_KEY=...` and `LLM_MODEL=<id>:free` | Uses OpenRouter's free models. That lineup changes often: https://openrouter.ai/models?max_price=0 |
| `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | Uses any OpenAI-compatible server (vLLM, Together, LM Studio, …) |
| `LLM_PROVIDER=ollama` | Forces the local model even if a key is set |

The status button at the top right shows the active provider and whether the key and model check out.

**Privacy note for hosted LLMs:** only the prompt leaves your machine. That is the question plus the chunks *this user is already authorized to read*. Unauthorized chunks never reach any model, and embeddings are computed inside your setup unless you choose a hosted service with `PRAG_EMBED_PROVIDER`.

### The UI

| Page | Who | What it does |
|---|---|---|
| **Chat** | everyone | Streaming answers with numbered sources, saved conversations, follow-up questions, ratings and Markdown export. **Share** a conversation by link: each viewer sees only what rests on documents they can read. **How this was answered** shows every step. If nothing readable is relevant, the model isn't called and you can request access instead. |
| **Library** | everyone | The documents you can read. Admins also upload files (PDF, Word, Markdown, HTML, text; several at once), edit, change access, set an owner and review date, restore old versions and delete. |
| **Access requests** | everyone | Ask for information. Admins approve (optionally granting a document) or deny. |
| **Access matrix** | admin | Documents × users, with the reason for every cell. |
| **Users** | admin | Accounts, roles, clearance, password resets. |
| **Exposure** | admin | Documents that contain passwords, card or bank numbers or contact details, or are open too widely. |
| **Workspace** | admin | Name, color, welcome text, suggested questions, notice, hiding sensitive data from the model, chat retention. |
| **Analytics** | auditor | Volume, answer rate, latency, ratings, most used documents, unanswered questions. |
| **Audit log** | auditor | Filter, inspect, export to CSV, verify the hash chain. |
| **Settings** | everyone | Your password and API keys; download or delete your data. |
| **Compare users** | demo mode | Asks one question as every user. |

Ctrl+K opens search and commands. Ctrl+Shift+O starts a new chat.

### Demo mode and real accounts

`start.bat` runs in **demo mode**: anyone can sign in as any sample user without a password, and the API keys in `data/users.yaml` work. Never use it with real data.

Without `PRAG_DEMO_MODE`, people sign in with a password and those API keys aren't created. `data/users.yaml` still provides the first accounts, so set a password for one admin and create the others in the app:

```powershell
.venv\Scripts\python -m prag.cli users set-password acme/frank
.venv\Scripts\python -m uvicorn prag.api:app --port 8000
```

If you ran demo mode on the same storage folder before, also run `prag.cli users revoke-seed-keys`. After the first start, accounts live in `storage/app.db`; later edits to `users.yaml` don't change existing accounts.

### Single sign-on

Works with OpenID Connect providers such as Microsoft Entra ID, Okta and Google. Copy `data/sso.example.yaml` to `data/sso.yaml`, map your groups to roles and clearance, set the environment variable that holds the client secret, and register `https://<your host>/auth/sso/callback` with the provider. Set `PRAG_PUBLIC_URL` if the app is behind a proxy. In Docker, mount the file: `volumes: ["./data/sso.yaml:/app/data/sso.yaml:ro"]`.

When somebody leaves, also disable their account under Users: their API keys work until then.

### Docker

```bash
docker compose up -d --build
docker compose exec ollama ollama pull nomic-embed-text
docker compose exec ollama ollama pull qwen2.5:7b          # only without a hosted-LLM key in .env
docker compose exec app python -m prag.cli ingest           # optional: the sample documents
docker compose exec app python -m prag.cli users set-password acme/frank
```

This runs a Qdrant server, so the CLI works while the app is running. The app listens on localhost only. To expose it, put a TLS reverse proxy in front that keeps the `Host` header (or list the public origin in `PRAG_ALLOWED_ORIGINS`), and set `FORWARDED_ALLOW_IPS` to the proxy's address so that cookies are marked `Secure`.

### Deploy a public demo to Vercel

The repository is ready to import: `vercel.json`, `pyproject.toml` and `.vercelignore` hold the configuration. The result is a public demo with the sample documents. The embedding model is part of the app, so Groq's free key is the only model key you need. Visitors pick a sample user without a password, can't change documents, users or settings, can't see each other's questions, and share a daily question limit.

1. **Push the code to GitHub**, including `prag/static/dist`. Vercel doesn't build the interface, so run `npm run build` in `web/` before committing interface changes. `.env` is ignored by Git and must stay that way.
2. In Vercel, choose **Add New → Project** and import the repository. Leave the build settings as they are. Set these environment variables:

   | Variable | Value |
   |---|---|
   | `PRAG_PUBLIC_DEMO` | `1` |
   | `GROQ_API_KEY` | A key from https://console.groq.com/keys. Use a separate one for the demo, so you can revoke it alone. |
   | `CRON_SECRET` | A random text of 16 characters or more, for example from `python -c "import secrets; print(secrets.token_urlsafe(32))"` |

3. **Add a database:** in the project, open **Storage**, create a **Neon** Postgres database in the region **Washington, D.C. (iad1)**, where `vercel.json` runs the app, and connect it to the project. This sets `DATABASE_URL`.
4. **Deploy** (or redeploy, if the first deployment ran before the database existed).
5. **Check:** `https://<your project>.vercel.app/health` should show `"ok": true` for `llm` and `embeddings`. Then ask "What are the salary bands for senior engineers?" as alice and as dave. Only alice should get an answer.

If something is missing, the sign-in page says "The server isn't ready" and names it. Other errors are in the project's **Logs**. After changing variables or connecting the database, **redeploy**: running deployments keep their old settings. If you gave the database a custom prefix when connecting it, set `PRAG_DATABASE_URL` to the same address yourself.

- **First visit after a pause:** the search index lives in memory and is rebuilt when an instance starts. The first request then takes a few seconds longer.
- **Limits:** 300 questions a day in total and 40 per network address, reset at midnight UTC. Change them with `PRAG_DAILY_QUESTIONS` and `PRAG_DAILY_QUESTIONS_PER_VISITOR`. **Compare users** counts as 7. Groq's own limit per minute still applies, so several visitors at once may have to wait.
- **English only:** the built-in embedding model doesn't understand other languages well.
- **What is stored:** visitors' questions and answers are deleted 7 days after the last use by a daily job (`/cron`). The audit log keeps the questions permanently.
- **Where data goes:** questions and the passages used to answer them go to Groq, and everything is stored in Neon. Use sample documents only.

This setup is for the demo. For real company documents, use Docker or your own server. Running real accounts on Vercel also needs a Qdrant server (`PRAG_QDRANT_URL`, `PRAG_QDRANT_API_KEY`), and uploads there are limited to about 4.5 MB.

### Frontend development

```powershell
cd web
npm install
npm run dev      # http://localhost:5173 with hot reload; API calls proxy to :8000
npm run build    # writes prag/static/dist, which FastAPI serves at /
```

### CLI

```powershell
.venv\Scripts\python -m prag.cli ingest                 # import data/docs; keeps documents edited in the app
.venv\Scripts\python -m prag.cli ingest --reset         # rebuild the whole index, uploads included
.venv\Scripts\python -m prag.cli demo
.venv\Scripts\python -m prag.cli ask --user dave "What are the salary bands?"
.venv\Scripts\python -m prag.cli audit tail --tenant acme -n 10
.venv\Scripts\python -m prag.cli audit verify
.venv\Scripts\python -m prag.cli users list
.venv\Scripts\python -m pip install -r requirements-dev.txt   # once, adds pytest
.venv\Scripts\python -m pytest            # runs without Ollama (fake embedder and LLM)
```

Set `PRAG_TEST_DATABASE_URL` to a PostgreSQL address to run the same tests on PostgreSQL. CI runs both.

The embedded Qdrant index can be opened by **one process at a time**. Stop the server before running `ingest`, `ask` or `demo`, or add documents through the UI instead. For multiple processes, run a Qdrant server (`docker run -p 6333:6333 qdrant/qdrant`) and set `PRAG_QDRANT_URL=http://localhost:6333`.

### Calling the API from PowerShell

In PowerShell, `curl` is an alias for `Invoke-WebRequest` and doesn't accept `-X`/`-H`. Use one of these instead:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/query -Headers @{ "X-API-Key" = "acme-dave-dev-key" } -ContentType "application/json" -Body '{"question":"What are the salary bands?"}'
curl.exe -X POST http://127.0.0.1:8000/query -H "X-API-Key: acme-dave-dev-key" -H "Content-Type: application/json" -d "{\"question\":\"What are the salary bands?\"}"
```

## How a query flows

```
session/key ► identity.Directory ──► User(tenant, roles, clearance)       (never from the request body)
                                         │
question ──► hybrid search: vectors + BM25 keywords, both only over what passes the filter
                     ──► Qdrant collection "tenant_<id>"                     (physical tenant isolation)
                        filter: tenant_id == t AND class_level <= clearance
                                AND (allowed_roles ∋ any(roles + "*") OR allowed_users ∋ user)
                                                                           (pre-filter inside the index)
                                         │
                        policy.can_access() on every hit                   (post-check, fails closed)
                                         │
                   no authorized chunks? ── yes ──► fixed "not found" answer, LLM never called
                                         │ no
                                   prompt ──► LLM
                                         │
                        audit.record(...) committed  ──► only then is the answer returned
```

## Access model (`prag/policy.py`)

A user can read a chunk only if **all** of these hold:
1. The user and the document are in the same tenant.
2. The user's clearance is at least the document's classification (`public < internal < confidential < restricted`).
3. One of these is true: `allowed_roles` contains `"*"`, the user has one of `allowed_roles`, or the user is listed in `allowed_users`.

Chunks inherit their document's ACL. Access metadata lives in the YAML front matter of each document (see `data/docs/`). If it is missing or invalid, ingestion fails. Documents are never indexed with an open-by-default ACL.

### After an answer was given

Saved answers contain document text, so the rule is checked again each time one is used. Every message remembers all documents it was derived from, including those behind earlier turns. If you lose access to one, or it is deleted, the answer is withheld from the screen and is no longer given to the model as conversation history. The question itself stays.

### What admins can't do

An admin manages users and documents of their own tenant **up to their own clearance**. They can't see titles of documents above it, reset the password of a higher-cleared user, grant a clearance above theirs, or change their own roles. Managing a document doesn't include reading it. An admin *can* change an ACL to include themselves; that is recorded in the audit log, so give the `auditor` role to someone else.

## API

Interactive docs are at `/docs`. Authenticate with the session cookie or an `X-API-Key` header (create keys in Settings). Unknown body fields such as `roles` or `tenant_id` are rejected (422).

| Endpoint | Who | Notes |
|---|---|---|
| `POST /auth/login`, `/auth/logout`, `/auth/password`; `/auth/api-keys` | user | Password and key changes need a session, not an API key |
| `GET /auth/methods`, `/auth/sso/start`, `/auth/sso/callback` | anyone | Single sign-on |
| `GET /me`, `/me/export` | user | Your resolved identity; your data |
| `POST /query` | user | One question, one JSON answer |
| `POST /chat` | user | Server-sent events: `start`, `token`…, `done` or `error`; saves the conversation |
| `/conversations`, `PUT /messages/{id}/feedback` | user | Your own only |
| `PUT /conversations/{id}/share`, `GET /shared/{id}` | user | Viewers see only what they could read themselves |
| `GET /workspace`; `PUT /workspace`, `GET /exposure` | user; `admin` | |
| `GET /documents`, `GET /documents/{id}` | user | 404 for both "missing" and "not yours" |
| `POST /documents`, `/documents/upload`, `PUT /documents/{id}/access`, `/lifecycle`, `DELETE`, `/versions` | `admin` | Own tenant, up to own clearance |
| `POST /access-requests`, `GET /access-requests/mine` | user | |
| `GET /access-requests`, `POST /access-requests/{id}/resolve` | `admin` | |
| `/users`, `GET /access/matrix` | `admin` | |
| `GET /audit`, `/audit/verify`, `/audit/export`, `/analytics` | `auditor` | Own tenant only |
| `GET /live`, `GET /health` | anyone | Process up; models reachable |
| `/demo/*` | demo mode only | |
| `GET /cron` | `CRON_SECRET` | Daily clean-up on Vercel |

### Settings

Set in `.env` or as environment variables, which take precedence.

| Setting | Default | |
|---|---|---|
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY` | auto | See above |
| `PRAG_EMBED_MODEL`, `OLLAMA_HOST` | `nomic-embed-text`, localhost | After changing the model, run `ingest --reset` |
| `PRAG_EMBED_PROVIDER` | `ollama` (`builtin` on Vercel) | `builtin`: small English model inside the app, no Ollama. `openai_compatible`: a hosted service. After a change, run `ingest --reset`. |
| `PRAG_EMBED_BASE_URL`, `PRAG_EMBED_API_KEY` | none | For `openai_compatible` |
| `PRAG_TOP_K` | 5 | Passages per question |
| `PRAG_MIN_SIMILARITY` | 0.44 for nomic, 0.5 for the built-in model, 0.35 for qwen3-embedding, else 0 | Less similar passages are dropped. Tune it on your own documents. |
| `PRAG_LEXICAL_MAX_CHUNKS` | 5000 | Keyword search is skipped for users who can read more chunks than this |
| `PRAG_STORAGE_DIR`, `PRAG_QDRANT_URL`, `PRAG_QDRANT_API_KEY` | `storage/`, embedded | |
| `PRAG_DATABASE_URL` | SQLite | A `postgresql://` address. Needs `PRAG_QDRANT_URL` too, except in the public demo. On Vercel, `DATABASE_URL` works as well. |
| `PRAG_SESSION_HOURS`, `PRAG_RATE_LIMIT_PER_MINUTE`, `PRAG_MAX_UPLOAD_MB` | 12, 30, 20 | |
| `PRAG_ALLOWED_ORIGINS` | none | Extra origins that may send writes |
| `PRAG_PUBLIC_URL`, `PRAG_SSO_FILE` | from the request, `data/sso.yaml` | Single sign-on |
| `PRAG_AUDIT_WEBHOOK_URL`, `PRAG_AUDIT_WEBHOOK_SECRET` | off | Sends every audit entry, signed, to a SIEM or other HTTP endpoint |
| `PRAG_AUDIT_STORE_ANSWER` | 0 | Store full answers in the audit log instead of only a hash |
| `PRAG_DEMO_MODE` | 0 | Sign in as anyone. Never with real data. |
| `PRAG_PUBLIC_DEMO` | 0 | Demo mode for strangers: read-only, visitors kept apart, daily limits |
| `PRAG_DAILY_QUESTIONS`, `PRAG_DAILY_QUESTIONS_PER_VISITOR` | 300, 40 | Public demo only |
| `CRON_SECRET` | none | Protects `/cron`, the daily clean-up on Vercel |

## What the tests prove

- `test_index_filter_equals_policy`: for every user, the set of documents the vector DB returns equals exactly the set the Python policy allows. Nothing leaks, and nothing the user is allowed to see is filtered out.
- `test_no_unauthorized_text_reaches_llm`: for every user and question (including a prompt-injection question), no unauthorized chunk text appears in the prompt.
- `test_postcheck_blocks_leak_from_buggy_index`: the vector store is replaced with one that returns a restricted chunk. The chunk is dropped, the LLM is not called, and the incident is logged.
- `test_audit_failure_fails_the_request`: if the audit write fails, no answer is returned.
- Audit tests: `UPDATE`/`DELETE` are blocked, and payload edits, row deletions, and column edits are each detected by `verify()`.
- `test_revoked_access_withholds_saved_answers_and_history`: after access is revoked, an old answer comes back neither on screen nor through the model's memory.
- `test_admin_cannot_escalate`, `test_old_sensitive_version_stays_protected`: the limits on admins, and on old versions of declassified documents.
- `test_nothing_is_streamed_if_the_audit_log_is_down`: streaming also fails closed.
- `tests/test_enterprise.py`: forged and replayed SSO responses are refused, shared conversations are cut down to what the viewer may read, and masking covers the whole prompt.
- `tests/test_public_demo.py`: visitors can't see each other's questions, changes are refused, and the daily limits hold when many questions arrive at once.
- API tests: forged roles are rejected, demo endpoints are hidden unless demo mode is on, and audit access is tenant-scoped.

## Why Qdrant and not Chroma

The first version used ChromaDB 1.5.x. Under repeated index builds, about 1% of collections ended up permanently failing **filtered** queries with `InternalError: Error finding id` or `Nothing found on disk`, while unfiltered queries still worked. Filtered search is the security boundary here, so it has to be dependable. Qdrant ran 300 index builds × 7 users with 0 errors and 0 cases where the filter disagreed with the policy. It also matches array fields natively (`allowed_roles ∋ any(...)`), so roles don't need to be flattened into flag keys.

## Known limits

- **Identity:** OpenID Connect only, no SAML or SCIM. Roles from groups are refreshed at sign-in.
- **Sensitive data detection** works by format. It can't recognize names, addresses or health information.
- **One process:** embedded Qdrant allows one process, and rate limits are counted per process. Use `PRAG_QDRANT_URL` and `PRAG_DATABASE_URL` for more, and rate-limit at the proxy.
- **Indexing is synchronous:** an upload request lasts until the document is embedded.
- **Scanned PDFs** need OCR first.
- **Audit anchoring:** forward the audit log (see Settings above) to a system the app's admins can't change. This catches someone who rewrites the whole SQLite file.
- **Storage location:** this project lives in a OneDrive folder. Sync can lock database files, so for real use set `PRAG_STORAGE_DIR` to a non-synced path.
- **Caching:** if you add an answer cache, include the tenant, roles, clearance and user in the key. Otherwise it becomes a leak path.
