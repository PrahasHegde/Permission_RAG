# Permission-aware multi-tenant RAG (open-source models)

> How it works and how it is built: see [ARCHITECTURE.md](ARCHITECTURE.md).

Every chunk carries access metadata. Retrieval is filtered by the caller's identity **before** anything reaches the LLM. An append-only, hash-chained audit log records what was retrieved, for whom.

Every model is open-weight:

| Part | Tool |
|---|---|
| LLM | **Groq free tier** serving `qwen/qwen3.8-27b` (when you add a key), otherwise local `qwen2.5:7b` via Ollama |
| Embeddings | `nomic-embed-text` via Ollama, always local |
| Vector store | Qdrant (embedded by default, or a Qdrant server via `PRAG_QDRANT_URL`) |
| Audit log | SQLite, hash-chained |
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

The sidebar's **Generation** card shows the active provider and whether the key and model check out.

**Privacy note for hosted LLMs:** only the prompt leaves your machine. That is the question plus the chunks *this user is already authorized to read*. Unauthorized chunks never reach any model, and embeddings are always computed locally.

### The UI

| Page | What it shows |
|---|---|
| **Chat** | Pick a user from the switcher at the top right and ask questions. Each answer shows cited sources (click a citation chip to open the chunk), relevance scores, and an expandable **retrieval trace**: the identity, the vector-DB pre-filter, the post-check result, and the generation step. If no authorized context exists, the answer card says the model was never called. The right panel lists what this user can and can't read. |
| **Compare users** | Asks one question as every user, in parallel on hosted models, with a summary of who got an answer. |
| **Access matrix** | Documents × users from `can_access()`. Click a user to act as them. |
| **Audit log** | Requires the `auditor` role (frank or gina). Shows stats, a filterable table, a detail drawer per entry, and hash-chain verification. As dave you get the server's 403. |
| **Documents** | Indexes a document with an ACL. Before you submit, it previews who will be able to read it. Requires the `admin` role (frank), and you can't classify a document above your own clearance. |

The theme follows your system (light or dark) and can be toggled from the header.

### Frontend development

```powershell
cd web
npm install
npm run dev      # http://localhost:5173 with hot reload; API calls proxy to :8000
npm run build    # writes prag/static/dist, which FastAPI serves at /
```

### CLI

```powershell
.venv\Scripts\python -m prag.cli ingest --reset
.venv\Scripts\python -m prag.cli demo
.venv\Scripts\python -m prag.cli ask --user dave "What are the salary bands?"
.venv\Scripts\python -m prag.cli audit tail --tenant acme -n 10
.venv\Scripts\python -m prag.cli audit verify
.venv\Scripts\python -m pytest            # runs without Ollama (fake embedder and LLM)
```

The embedded Qdrant index can be opened by **one process at a time**. Stop the server before running `ingest`, `ask` or `demo`, or add documents through the UI instead. For multiple processes, run a Qdrant server (`docker run -p 6333:6333 qdrant/qdrant`) and set `PRAG_QDRANT_URL=http://localhost:6333`.

### Calling the API from PowerShell

In PowerShell, `curl` is an alias for `Invoke-WebRequest` and doesn't accept `-X`/`-H`. Use one of these instead:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/query -Headers @{ "X-API-Key" = "acme-dave-dev-key" } -ContentType "application/json" -Body '{"question":"What are the salary bands?"}'
curl.exe -X POST http://127.0.0.1:8000/query -H "X-API-Key: acme-dave-dev-key" -H "Content-Type: application/json" -d "{\"question\":\"What are the salary bands?\"}"
```

## How a query flows

```
X-API-Key ──► identity.Directory ──► User(tenant, roles, clearance)       (never from the request body)
                                         │
question ──► embed ──► Qdrant collection "tenant_<id>"                     (physical tenant isolation)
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

## API

| Endpoint | Who | Notes |
|---|---|---|
| `GET /` | anyone | Web UI |
| `GET /health` | anyone | Whether Ollama is reachable and both models are present |
| `GET /me` | any user | Shows your resolved identity |
| `POST /query` | any user | `{"question": ...}`. Extra fields such as `roles` or `tenant_id` are rejected (422). |
| `POST /documents` | `admin` | Indexes into the caller's own tenant only, and never above the caller's clearance |
| `GET /audit` | `auditor` | Returns entries for the caller's own tenant only |
| `GET /audit/verify` | `auditor` | Checks the hash chain |
| `GET /demo/users`, `/demo/matrix` | demo mode only | Exposes demo API keys to the UI. **Never set `PRAG_DEMO_MODE` in production.** |

Settings come from `.env` or environment variables (real environment variables take precedence): `LLM_PROVIDER`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY`, `PRAG_EMBED_MODEL`, `OLLAMA_HOST`, `PRAG_TOP_K`, `PRAG_STORAGE_DIR`, `PRAG_QDRANT_URL`, `PRAG_DEMO_MODE`, and `PRAG_AUDIT_STORE_ANSWER=1`. The last one stores full answers in the audit log; by default only a SHA-256 of each answer is stored.

## What the tests prove

- `test_index_filter_equals_policy`: for every user, the set of documents the vector DB returns equals exactly the set the Python policy allows. Nothing leaks, and nothing the user is allowed to see is filtered out.
- `test_no_unauthorized_text_reaches_llm`: for every user and question (including a prompt-injection question), no unauthorized chunk text appears in the prompt.
- `test_postcheck_blocks_leak_from_buggy_index`: the vector store is replaced with one that returns a restricted chunk. The chunk is dropped, the LLM is not called, and the incident is logged.
- `test_audit_failure_fails_the_request`: if the audit write fails, no answer is returned.
- Audit tests: `UPDATE`/`DELETE` are blocked, and payload edits, row deletions, and column edits are each detected by `verify()`.
- API tests: forged roles are rejected, demo endpoints are hidden unless demo mode is on, and audit access is tenant-scoped.

## Why Qdrant and not Chroma

The first version used ChromaDB 1.5.x. Under repeated index builds, about 1% of collections ended up permanently failing **filtered** queries with `InternalError: Error finding id` or `Nothing found on disk`, while unfiltered queries still worked. Filtered search is the security boundary here, so it has to be dependable. Qdrant ran 300 index builds × 7 users with 0 errors and 0 cases where the filter disagreed with the policy. It also matches array fields natively (`allowed_roles ∋ any(...)`), so roles don't need to be flattened into flag keys.

## Production hardening (next steps)

- **Identity:** replace `identity.Directory` with OIDC/JWT validation and map IdP groups to roles. This is the only file that needs to change.
- **ACL sync:** when permissions change in the source system, re-run `upsert_document`, which deletes the old chunks first.
- **Audit anchoring:** periodically export `head_hash()` to write-once storage or a SIEM. This catches someone who rewrites the whole SQLite file.
- **Relevance cutoff:** drop hits above a distance threshold, so fewer unrelated (though authorized) chunks go into the prompt.
- **Storage location:** this project lives in a OneDrive folder. Sync can lock database files, so for real use set `PRAG_STORAGE_DIR` to a non-synced path.
- **Caching:** if you add a semantic or answer cache, include the tenant, roles, and clearance in the cache key. Otherwise the cache becomes a leak path.
