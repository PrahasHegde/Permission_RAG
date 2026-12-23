# Reference

Back to the [README](../README.md).

## Settings

Set in `.env` or as environment variables, which take precedence.

| Setting | Default | |
|---|---|---|
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY` | auto | See [Model providers](#model-providers) |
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

## Model providers

| Setting | Effect |
|---|---|
| `GROQ_API_KEY=...` | Uses Groq. By default it picks the first available of `qwen/qwen3.8-27b`, `openai/gpt-oss-120b`, … (Groq retires models over time). Set `LLM_MODEL=...` to pin one. |
| `OPENROUTER_API_KEY=...` and `LLM_MODEL=<id>:free` | Uses OpenRouter's free models. That lineup changes often: https://openrouter.ai/models?max_price=0 |
| `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | Uses any OpenAI-compatible server (vLLM, Together, LM Studio, …) |
| `LLM_PROVIDER=ollama` | Forces the local model even if a key is set |

The status button at the top right shows the active provider and whether the key and model check out.

**Privacy note for hosted LLMs:** only the prompt leaves your machine. That is the question plus the chunks *this user is already authorized to read*. Unauthorized chunks never reach any model, and embeddings are computed inside your setup unless you choose a hosted service with `PRAG_EMBED_PROVIDER`.

## HTTP API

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

### Calling the API from PowerShell

In PowerShell, `curl` is an alias for `Invoke-WebRequest` and doesn't accept `-X`/`-H`. Use one of these instead:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/query -Headers @{ "X-API-Key" = "acme-dave-dev-key" } -ContentType "application/json" -Body '{"question":"What are the salary bands?"}'
curl.exe -X POST http://127.0.0.1:8000/query -H "X-API-Key: acme-dave-dev-key" -H "Content-Type: application/json" -d "{\"question\":\"What are the salary bands?\"}"
```

## Command line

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

