<div align="center">

# Permission RAG

**Ask questions about company documents. Every answer uses only what the person asking is allowed to read.**

[![CI](https://github.com/PrahasHegde/Permission_RAG/actions/workflows/ci.yml/badge.svg)](https://github.com/PrahasHegde/Permission_RAG/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-20232A?logo=react)
![Qdrant](https://img.shields.io/badge/Vector_search-Qdrant-DC244C)

### [Try the live demo](https://permission-rag.vercel.app/#chat)

[Features](#features) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Deployment](docs/deployment.md) · [Reference](docs/reference.md) · [Architecture guide](ARCHITECTURE.md)

</div>

## The problem

An AI assistant that searches all of a company's documents can reveal salaries, financials or confidential plans to anyone who asks. Telling the model to keep secrets isn't protection, because prompts can be tricked.

Permission RAG enforces access **before** the model is involved. Text a user may not read is never retrieved for them, so it can't appear in an answer.

## Same question, different people

*"What are the salary bands for senior engineers?"*

| Alice, HR | Dave, intern |
|---|---|
| ![Alice gets the salary band with a link to its source](docs/images/answer-alice.png) | ![Dave is told that nothing was found and can request access](docs/images/answer-dave.png) |
| Gets the answer, with its source. | Gets no answer. The language model was never called. |

**Try it yourself:** open the [live demo](https://permission-rag.vercel.app/#chat), choose a user (no sign-up), ask a question, then switch users at the top right. The documents are made up, changes are switched off, and questions are limited per day. Please don't enter anything confidential.

## Features

| Feature | What it does |
|---|---|
| **Chat with sources** | Streaming answers with numbered citations, follow-up questions, saved conversations and Markdown export |
| **Access control** | Organizations kept apart, classification levels, roles and individual grants, checked twice per question |
| **Safe sharing** | People who open a shared conversation see only the parts they could read themselves |
| **Access requests** | People ask for missing information; admins approve or deny |
| **Audit log** | Records who asked what and which documents were used, in a hash chain that reveals tampering. Can be forwarded to a security monitoring system. |
| **Document library** | PDF, Word, Markdown, HTML and text, with versions, owners and review dates |
| **Data protection** | Finds documents with passwords, card or bank numbers, or access that is too wide. Can hide such values from the model. |
| **Administration** | Users, access matrix, usage analytics, retention periods, API keys |
| **Single sign-on** | OpenID Connect, for example Microsoft Entra ID, Okta or Google |

<details>
<summary><b>Screenshot: the access matrix</b></summary>

Every document and every user, with the result of the same rule that protects the answers.

![Access matrix of documents and users](docs/images/access-matrix.png)

</details>

## How it works

```mermaid
flowchart TD
    A["Question"] --> B["Identify the user<br/>roles and clearance come from the server"]
    B --> C["Search only what this user may read<br/>vectors + keywords"]
    C --> D["Check every passage again<br/>independent of the search"]
    D --> E{"Anything relevant?"}
    E -- no --> F["'Not found'<br/>the model is never called"]
    E -- yes --> G["Language model answers<br/>from these passages only"]
    F --> H["Write the audit entry"]
    G --> H
    H --> I["Release the answer"]
```

A user can read a document only if **all** of these are true:

1. It belongs to their organization.
2. Their clearance is at least its classification: `public < internal < confidential < restricted`.
3. It is open to everyone in the organization, to one of their roles, or to them personally.

Design principles:

- **It fails closed.** If the audit entry can't be written, no answer is given. Documents without valid access rules are not indexed.
- **Rights apply immediately.** Saved answers are checked again whenever they are shown. If someone loses access to a document, older answers based on it disappear too.
- **Admins have limits.** They manage documents and users only up to their own clearance, and managing a document doesn't include reading it. An admin can change access rules to include themselves; the audit log records it.

The [architecture guide](ARCHITECTURE.md) explains every part and the concepts behind it, including the [threat model](ARCHITECTURE.md#33-threat-model).

## Technology

| Layer | Used here |
|---|---|
| Language model | Open-weight models: `qwen/qwen3.8-27b` through Groq, or `qwen2.5:7b` locally through Ollama. Any OpenAI-compatible service works. |
| Embeddings | `nomic-embed-text` through Ollama, or `bge-small-en-v1.5` built into the app |
| Search | Qdrant vector search combined with BM25 keyword search |
| Backend | Python, FastAPI |
| Storage | SQLite or PostgreSQL |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4 |

With a hosted language model, the question, recent turns of the conversation and the permitted passages are sent to that provider. With a local model, no document text or question leaves your machine.

## Quick start

You need [Python 3.11+](https://www.python.org/), [Node.js](https://nodejs.org/) and [Ollama](https://ollama.com/), with Ollama running.

**Windows**

```powershell
git clone https://github.com/PrahasHegde/Permission_RAG.git
cd Permission_RAG
.\start.bat
```

This installs everything, downloads the models, loads the sample documents and opens http://127.0.0.1:8000. It runs in demo mode, where anyone can sign in as a sample user. **Don't use demo mode with real data.**

**Faster answers (optional):** create a free key at [console.groq.com](https://console.groq.com/keys) and add it to `.env` as `GROQ_API_KEY=...`. Without it, a local model answers, which can take 20 to 30 seconds on a small graphics card.

**Linux, macOS or a server:** use [Docker](docs/deployment.md#docker).

| Next step | Where |
|---|---|
| Host a public demo on Vercel | [Deployment](docs/deployment.md#deploy-a-public-demo-to-vercel) |
| Use real accounts or single sign-on | [Deployment](docs/deployment.md#demo-mode-and-real-accounts) |
| Settings, HTTP API, command line | [Reference](docs/reference.md) |

## Development

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest       # needs no models and no network

cd web
npm install
npm run dev                          # http://localhost:5173, uses the server on port 8000
npm run build                        # writes prag/static/dist
```

Commit `prag/static/dist` after interface changes, because Vercel doesn't build it.

| Folder | Contents |
|---|---|
| `prag/` | Server |
| `web/` | Interface |
| `data/` | Sample documents and users, built-in embedding model |
| `tests/` | Tests |
| `docs/` | Deployment and reference |

### What the tests prove

CI runs 193 test cases on every push to `main`, on both SQLite and PostgreSQL. Among other things, they show that:

- for every sample user, the search returns exactly the documents the access policy allows;
- no unauthorized text reaches a prompt, even with a prompt-injection question;
- a deliberately broken search index is caught by the second check;
- no answer is released if the audit log is unavailable, and changes to the log are detected;
- revoked access hides old answers and removes them from the model's memory;
- admins can't raise their own rights, and forged sign-on responses are refused.

## Known limits

- **Sources:** documents are uploaded or read from a folder. There are no connectors for SharePoint or Google Drive yet.
- **Sign-on:** OpenID Connect only, no SAML or SCIM.
- **Sensitive data:** detection works by format, so it doesn't recognize names, addresses or health information.
- **Scanned PDFs** need text recognition (OCR) first.
- **Scale:** designed for one server. Rate limits are counted per process.
- **Storage:** don't keep the data folder in a synced folder such as OneDrive, which can lock database files. Set `PRAG_STORAGE_DIR` instead.

See [limits and roadmap](ARCHITECTURE.md#34-limits-and-roadmap) for the full list.
