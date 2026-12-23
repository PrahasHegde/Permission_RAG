# Deployment

Back to the [README](../README.md). Settings are listed in the [reference](reference.md#settings).

## Deploy a public demo to Vercel

Live example: https://permission-rag.vercel.app/#chat

The repository is ready to import: `vercel.json`, `pyproject.toml` and `.vercelignore` hold the configuration. The result is a public demo with the sample documents. The embedding model is part of the app, so Groq's free key is the only model key you need. Visitors pick a sample user without a password, can't change documents, users or settings, can't see each other's questions, and share a daily question limit.

1. **Push the code to GitHub**, including `prag/static/dist`. Vercel doesn't build the interface, so run `npm run build` in `web/` before committing interface changes. `.env` is ignored by Git and must stay that way.
2. In Vercel, choose **Add New → Project** and import the repository. Leave the build settings as they are. Set these environment variables:

   | Variable | Value |
   |---|---|
   | `PRAG_PUBLIC_DEMO` | `1` |
   | `GROQ_API_KEY` | A key from https://console.groq.com/keys. Use a separate one for the demo, so you can revoke it alone. |
   | `CRON_SECRET` | A random text of 16 characters or more, for example from `python -c "import secrets; print(secrets.token_urlsafe(32))"` |

3. **Add a database:** in the project, open **Storage**, create a **Neon** Postgres database in the region **Washington, D.C. (iad1)**, where `vercel.json` runs the app, and connect it to the project. This sets `DATABASE_URL`. The database must be new and empty: one that already holds another project's tables, or a Neon branch of it, stops the app with "another application's tables" or `DuplicateTable`.
4. **Deploy** (or redeploy, if the first deployment ran before the database existed).
5. **Check:** `https://<your project>.vercel.app/health` should show `"ok": true` for `llm` and `embeddings`. Then ask "What are the salary bands for senior engineers?" as alice and as dave. Only alice should get an answer.

If something is missing, the sign-in page says "The server isn't ready" and names it. Other errors are in the project's **Logs**. After changing variables or connecting the database, **redeploy**: running deployments keep their old settings. If you gave the database a custom prefix when connecting it, set `PRAG_DATABASE_URL` to the same address yourself.

- **First visit after a pause:** the search index lives in memory and is rebuilt when an instance starts. The first request then takes a few seconds longer.
- **Limits:** 300 questions a day in total and 40 per network address, reset at midnight UTC. Change them with `PRAG_DAILY_QUESTIONS` and `PRAG_DAILY_QUESTIONS_PER_VISITOR`. **Compare users** counts as 7. Groq's own limit per minute still applies, so several visitors at once may have to wait.
- **English only:** the built-in embedding model doesn't understand other languages well.
- **What is stored:** visitors' questions and answers are deleted 7 days after the last use by a daily job (`/cron`). The audit log keeps the questions permanently.
- **Where data goes:** questions and the passages used to answer them go to Groq, and everything is stored in Neon. Use sample documents only.

This setup is for the demo. For real company documents, use Docker or your own server. Running real accounts on Vercel also needs a Qdrant server (`PRAG_QDRANT_URL`, `PRAG_QDRANT_API_KEY`), and uploads there are limited to about 4.5 MB.

## Docker

```bash
docker compose up -d --build
docker compose exec ollama ollama pull nomic-embed-text
docker compose exec ollama ollama pull qwen2.5:7b          # only without a hosted-LLM key in .env
docker compose exec app python -m prag.cli ingest           # optional: the sample documents
docker compose exec app python -m prag.cli users set-password acme/frank
```

This runs a Qdrant server, so the CLI works while the app is running. The app listens on localhost only. To expose it, put a TLS reverse proxy in front that keeps the `Host` header (or list the public origin in `PRAG_ALLOWED_ORIGINS`), and set `FORWARDED_ALLOW_IPS` to the proxy's address so that cookies are marked `Secure`.

## Demo mode and real accounts

`start.bat` runs in **demo mode**: anyone can sign in as any sample user without a password, and the API keys in `data/users.yaml` work. Never use it with real data.

Without `PRAG_DEMO_MODE`, people sign in with a password and those API keys aren't created. `data/users.yaml` still provides the first accounts, so set a password for one admin and create the others in the app:

```powershell
.venv\Scripts\python -m prag.cli users set-password acme/frank
.venv\Scripts\python -m uvicorn prag.api:app --port 8000
```

If you ran demo mode on the same storage folder before, also run `prag.cli users revoke-seed-keys`. After the first start, accounts live in `storage/app.db`; later edits to `users.yaml` don't change existing accounts.

## Single sign-on

Works with OpenID Connect providers such as Microsoft Entra ID, Okta and Google. Copy `data/sso.example.yaml` to `data/sso.yaml`, map your groups to roles and clearance, set the environment variable that holds the client secret, and register `https://<your host>/auth/sso/callback` with the provider. Set `PRAG_PUBLIC_URL` if the app is behind a proxy. In Docker, mount the file: `volumes: ["./data/sso.yaml:/app/data/sso.yaml:ro"]`.

When somebody leaves, also disable their account under Users: their API keys work until then.

## Before real use

Work through the [checklist](../ARCHITECTURE.md#checklist-before-real-use) in the architecture guide.
