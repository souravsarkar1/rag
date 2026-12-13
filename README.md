# ViralLens

**ViralLens** is a local-first, AI-powered PDF document intelligence application built with **Retrieval-Augmented Generation (RAG)**. Users upload PDF documents (including scanned PDFs via automatic OCR fallback), manage versioned replacements, and ask natural-language questions that return grounded Markdown answers with page-level source citations.

> **Component Documentation:**
> - [Backend README](./backend/README.md) — FastAPI, PostgreSQL/pgvector, Ollama, PDF/OCR ingestion, RAG pipeline, and API reference.
> - [Frontend README](./frontend/README.md) — Next.js 16 (App Router), React 19, Redux Toolkit, Axios auth/interceptors, and UI architecture.

---

## Table of Contents

1. [How to Run It](#how-to-run-it)
2. [How It Works](#how-it-works)
3. [Decisions and Trade-offs](#decisions-and-trade-offs)
4. [What We Chose Not to Build (and Why)](#what-we-chose-not-to-build-and-why)
5. [Biggest Risks in This Product](#biggest-risks-in-this-product)

---

## How to Run It

### Prerequisites

- **Python 3.12+** and [`uv`](https://docs.astral.sh/uv/) (for local backend development)
- **Node.js 20+** and `npm` (for the Next.js frontend)
- **Docker & Docker Compose** (recommended for PostgreSQL + `pgvector`)
- **[Ollama](https://ollama.com/)** running locally for embeddings and LLM inference

### 1. Start Ollama and Pull Required Models

```bash
ollama pull qwen2.5:3b
ollama pull nomic-embed-text
ollama serve
```

### 2. Configure Environment Variables

**Backend (`backend/.env`):**

```bash
cp backend/.env.example backend/.env
```

Update `backend/.env` with a local database URL and a strong `JWT_SECRET_KEY` (at least 32 characters — the backend rejects the default placeholder at startup):

```env
APP_NAME=ViralLens
APP_ENV=development
DEBUG=true
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/virallens
JWT_SECRET_KEY=replace_with_at_least_32_random_characters_secret_key
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
REFRESH_TOKEN_EXPIRE_DAYS=7
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_LLM_MODEL=qwen2.5:3b
OLLAMA_EMBEDDING_MODEL=nomic-embed-text
OLLAMA_KEEP_ALIVE=15m
UPLOAD_DIR=storage/uploads
MAX_UPLOAD_SIZE_MB=25
CHUNK_SIZE=700
CHUNK_OVERLAP=100
RETRIEVAL_TOP_K=5
SIMILARITY_THRESHOLD=0.35
FRONTEND_URL=http://localhost:3000
```

**Frontend (`frontend/.env.local`):**

```bash
cp frontend/.env.example frontend/.env.local
```

Ensure `NEXT_PUBLIC_API_URL` includes the `/api/v1` prefix used by the FastAPI router:

```env
NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1
```

### 3. Run the Stack

#### Option A: Docker Compose (Postgres + Backend) + Local Frontend (Recommended)

```bash
# Start PostgreSQL (pgvector) and FastAPI backend
docker compose up -d --build

# Run database migrations
docker compose exec backend uv run alembic upgrade head
```

> **Linux Docker note:** `docker-compose.yml` reaches host Ollama via `http://host.docker.internal:11434`. On Linux, add `extra_hosts: ["host.docker.internal:host-gateway"]` to the `backend` service or run Ollama as a Compose service.

Then start the frontend in a separate terminal:

```bash
cd frontend
npm install
npm run dev
```

#### Option B: Fully Local Development (Docker only for PostgreSQL)

```bash
# 1. Start PostgreSQL with pgvector
docker compose up -d postgres

# 2. Install backend dependencies, migrate, and run FastAPI
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 3. In another terminal, install and run Next.js
cd frontend
npm install
npm run dev
```

### 4. Access the Application

| Service | URL |
|---|---|
| Frontend UI | `http://localhost:3000` |
| Backend API | `http://localhost:8000/api/v1` |
| Swagger Docs (`DEBUG=true`) | `http://localhost:8000/docs` |
| Readiness Probe | `http://localhost:8000/api/v1/health/ready` |

### 5. Running Tests & Checks

```bash
# Backend tests (requires a local PostgreSQL DB named `virallens_test` with pgvector enabled)
cd backend
uv run pytest -v

# Frontend lint & production build check
cd frontend
npm run lint
npm run build
```

---

## How It Works

### End-to-End Architecture

```text
┌──────────────────────────────────────────────────────────┐
│                  Next.js 16 Frontend                     │
│  App Router • Redux Toolkit • Axios (withCredentials)    │
│  Dropzone Upload • 2s Status Polling • Markdown + Cites  │
└────────────────────────────┬─────────────────────────────┘
                             │ HTTP/JSON + HttpOnly Cookies (/api/v1)
                             ▼
┌──────────────────────────────────────────────────────────┐
│                 FastAPI Async Backend                    │
│  Auth (JWT) • Document Service • Chat & RAG Service      │
│  BackgroundTasks Ingestion • ORJSONResponse              │
└───┬───────────────────────┬──────────────────────────┬───┘
    │                       │                          │
    ▼                       ▼                          ▼
┌──────────────┐   ┌────────────────────┐    ┌─────────────────────┐
│ Local Disk   │   │ PostgreSQL 16      │    │ Local Ollama        │
│ PDF Uploads  │   │ + pgvector (768d)  │    │ • nomic-embed-text  │
│ (UUID files) │   │ Users, Docs,       │    │ • qwen2.5:3b        │
│              │   │ Chunks, Chats, Msgs│    │ + RapidOCR (in-proc)│
└──────────────┘   └────────────────────┘    └─────────────────────┘
```

### 1. Document Ingestion Pipeline

1. **Validation & Deduplication:** `POST /api/v1/documents/upload` verifies `.pdf` extension, `application/pdf` MIME type, size (`<= 25 MB`), and `%PDF-` magic bytes. It computes a SHA-256 `content_hash` and rejects duplicate active uploads for the same user.
2. **Async Background Processing:** The PDF is stored under `storage/uploads/<uuid>.pdf` and a `Document` row is committed with status `pending`. FastAPI `BackgroundTasks` runs `process_document`:
   - **Text extraction + OCR fallback:** `PDFService` extracts text page-by-page using PyMuPDF inside `asyncio.to_thread`. If a page yields no selectable text (scanned/image-only PDF), it renders the page at `120 DPI` and runs local `RapidOCR` (`rapidocr-onnxruntime`) to extract text. Password-protected PDFs are rejected.
   - **Chunking:** Each page is split into sentence-aware chunks (~700 estimated tokens, ~100-token overlap) preserving exact `page_start`/`page_end` metadata.
   - **Batch Embeddings:** Chunks are embedded in batches of 32 via Ollama (`/api/embed` with automatic fallback to legacy `/api/embeddings`) using `nomic-embed-text` (768 dimensions) and saved to `document_chunks`.
   - **Status Lifecycle:** `pending` → `processing` → `processed` (or `failed` with `processing_error`). The frontend polls every 2 seconds while any document is `pending` or `processing`.

### 2. Safe Document Versioning (Replace)

When a user replaces a document (`POST /api/v1/documents/{id}/replace`):
- A new `Document` row is created with `version_number = old + 1`, `replaces_document_id = old.id`, and `is_active_version = false`.
- The new version is processed in the background. Only after extraction, chunking, and embedding succeed does `activate_new_version` deactivate the old version and activate the new one.
- If processing fails, the previous active version remains searchable with zero downtime.

### 3. RAG Query & Chat Pipeline

When a user sends a message (`POST /api/v1/chat`):
1. **Conversation History:** Up to the last 6 messages of the conversation are loaded for multi-turn continuity (or a new conversation is created with a title derived from the first question).
2. **Intent Routing:**
   - Pure greetings, thanks, or capability questions are answered immediately without calling the LLM, listing the user's ready documents.
   - Broad summary/overview queries (matched via regex, e.g., *"summarize my document"*, *"overview"*, *"fetch everything"*) bypass vector search and retrieve up to 16 sequential chunks across the user's most recently uploaded processed active documents.
   - Specific questions embed the query via `nomic-embed-text` and run a `pgvector` cosine similarity search filtered strictly by `user_id`, `is_active_version = true`, and `status = 'processed'` (`top_k = 5`, `similarity_threshold = 0.35`, with an automatic relaxed fallback to `0.18` if nothing passes `0.35`).
3. **Grounded Generation & Citations:** Retrieved chunks are formatted with `[Document: <name>, page <n>]` headers and injected into a prompt instructing `qwen2.5:3b` (`temperature = 0.2`, `num_ctx = 4096`, `num_predict = 1024`) to answer strictly from context, treat document content as untrusted data, flag conflicts, and cite sources.
4. **Persistence & UI Rendering:** User and assistant messages (plus deduplicated citation excerpts) are stored in PostgreSQL and rendered in Markdown with expandable source cards and copy-to-clipboard actions.

---

## Decisions and Trade-offs

| Decision | Why We Made It | Trade-off Accepted |
|---|---|---|
| **Local Ollama (`qwen2.5:3b` + `nomic-embed-text`) instead of cloud LLM APIs** | Zero per-token API cost, complete data privacy (PDFs never leave the machine), predictable local development, and fast startup warmup (`keep_alive: 15m`). | Significantly lower reasoning capacity, smaller effective context window (`num_ctx = 4096`), weaker instruction-following/prompt-injection resilience, and slower CPU inference compared to frontier cloud models. |
| **PostgreSQL + `pgvector` as a single datastore** | One database for relational metadata, user isolation, version flags, and 768-dim vectors. Eliminates cross-store synchronization bugs when deleting or replacing document versions. | Lower raw ANN throughput at massive scale than specialized vector databases; relational joins + metadata filters alongside vector indexes require careful index tuning. |
| **FastAPI `BackgroundTasks` instead of Celery / ARQ + Redis** | Keeps local setup lightweight (only Postgres + Ollama) with zero extra broker infrastructure. | Jobs are in-memory and non-durable — a server restart mid-processing leaves documents permanently stuck in `pending` or `processing`, with no retry queue or horizontal worker scaling. |
| **PyMuPDF + `RapidOCR` (120 DPI, angle cls disabled) fallback** | Handles both native digital PDFs (fast path) and scanned/image PDFs without requiring system Tesseract binaries. | OCR runs CPU-bound in a worker thread inside the API process, competing with web traffic; 120 DPI and no angle classification prioritize speed over OCR accuracy on dense, skewed, or tabular scans. |
| **Per-page sentence chunking with heuristic token counts (`len // 4`)** | Guarantees exact single-page attribution for citations and avoids adding heavy tokenizer dependencies. | Sentences split across page breaks lose continuity; `len // 4` is inaccurate for non-ASCII, code, or numeric tables; `chunk_index` currently resets per page rather than across the full document. |
| **Two-tier cosine threshold (`0.35` → `0.18` fallback) + regex overview bypass** | Avoids frustrating "no context found" dead-ends for broad summaries or slightly paraphrased questions where raw cosine search performs poorly. | Lowering the threshold to `0.18` can pull weakly related chunks into context; regex routing is brittle for phrasing variations, and the 16-chunk cap truncates long multi-page documents during summarization. |
| **Non-streaming chat responses** | Simplifies persistence (atomic message + citation save), error handling, and Redux state management. | Higher perceived latency (user waits for full LLM generation behind a `"Thinking..."` spinner instead of reading tokens as they stream). |
| **Next.js App Router (client-driven) + Redux Toolkit + 2s polling** | Predictable centralized state for auth, documents, and chat with straightforward Axios interceptors and zero WebSocket/SSE infrastructure. | No SSR data preloading or server-side auth middleware; 2-second polling creates extra background HTTP requests while documents process. |

---

## What We Chose Not to Build (and Why)

1. **Durable Distributed Task Queue (Celery / ARQ / Redis):** Deferred to keep local onboarding minimal and avoid operational overhead during the initial product stage.
2. **Streaming Chat Responses (SSE / WebSockets):** `OllamaService.chat_completion_stream` exists as a backend primitive, but end-to-end streaming was deferred to avoid complicating partial-message persistence, error recovery, and citation synchronization before core RAG quality is locked in.
3. **Hybrid Search (BM25 + Dense) & Cross-Encoder Reranking:** Skipped to keep retrieval simple and fast inside single-query `pgvector`. Exact-keyword queries (IDs, acronyms, error codes) are therefore less reliable than semantic queries.
4. **Conversational Query Rewriting:** Follow-up questions are sent verbatim to vector search (while conversation history is passed only to the LLM). Query rewriting adds an extra LLM round-trip per turn, which is costly on a local 3B model.
5. **Per-Document Chat Scoping & Inline PDF Viewer:** Chat currently searches across *all* of a user's active processed documents rather than letting users pin specific files or click a citation to jump to a highlighted PDF page. Deferred to keep the first release focused on core upload-and-ask flows.
6. **Non-PDF Formats & Complex Table Parsing:** Only PDFs are accepted (no DOCX, CSV, HTML, Markdown), and table layouts are extracted as flat text rather than structured Markdown tables (`pdfplumber`/layout models) to avoid fragile parsing pipelines.
7. **Object Storage (S3 / MinIO):** Files are written directly to local disk (`storage/uploads`), avoiding cloud storage setup during local development.
8. **OAuth, Password Reset, Profile Updates & Password Changes (Backend):** OAuth buttons, "Forgot password?" links, and Settings profile/password forms exist in the frontend UI as visual scaffolding, but their backend workflows and email infrastructure were intentionally deferred in favor of core email/password authentication.
9. **Multi-User Collaboration, RBAC & Document Sharing:** Strict single-owner isolation (`user_id`) was chosen to keep authorization simple and prevent cross-tenant leakage.
10. **Rate Limiting, Audit Logs & Observability Stack:** Deferred to infrastructure/reverse-proxy layers (e.g., Nginx/API gateway + OpenTelemetry) rather than embedded in the MVP application code.

---

## Biggest Risks in This Product

### 1. Hallucination, Grounding Drift & Prompt Injection on a 3B Local Model (High)
- **Risk:** `qwen2.5:3b` is small and prone to extrapolating beyond provided excerpts, misattributing page citations, or following malicious instructions embedded inside untrusted PDFs (indirect prompt injection) despite system prompt rules.
- **Why it matters:** Users trust cited answers as authoritative. A confident hallucination with a plausible-looking citation card undermines product credibility faster than an explicit refusal.

### 2. Retrieval Blind Spots & `pgvector` Index Recall Degradation (High)
- **Risk:**
  - Migration `001_initial_schema.py` creates an `ivfflat (lists = 100)` index on an **empty** `document_chunks` table. Because IVFFlat trains cluster centroids at index creation time, an index built on empty data yields poor recall until reindexed (or replaced with HNSW).
  - Follow-up questions (e.g., *"tell me more about the second point"*) are embedded without query rewriting, often retrieving irrelevant chunks.
  - Overview/summary queries hard-cap at 16 chunks ordered by newest document, silently omitting the rest of large PDFs or older uploaded documents.
  - `chunk_index` resets per page rather than sequentially across a document, which can scramble chunk ordering when sorting by `chunk_index`.

### 3. Auth & Frontend/Backend Contract Mismatches (High)
- **Risk:** Several concrete auth/API gaps exist between frontend and backend today:
  - **Token refresh contract mismatch:** Backend `POST /api/v1/auth/refresh` requires `{ "refresh_token": "..." }` in the JSON body, while frontend `axios.ts` posts `{}` expecting cookie-based refresh and reads `response.data.accessToken` (camelCase) while backend returns `access_token` (snake_case). Silent token refresh on `401` will therefore fail.
  - **Dual token handling:** Backend authenticates strictly via the `access_token` **HttpOnly cookie** (`get_current_user_from_cookie`) and ignores `Authorization: Bearer`, while frontend also stores `accessToken` in `localStorage` (exposed to XSS) and checks `localStorage` to decide whether to initialize auth.
  - **No token revocation:** Refresh and access tokens are stateless JWTs; logout only clears cookies, so a stolen token stays valid until expiration.
  - **Client-only route protection:** Dashboard routes have no Next.js server middleware guard; unauthenticated users can briefly render dashboard shells before client-side redirects trigger.
  - **Unwired UI actions:** Settings calls `PATCH /api/v1/users/me` and `POST /api/v1/auth/change-password` (neither exists on the backend), and login displays non-functional OAuth buttons and a `/forgot-password` link with no route.

### 4. Operational Durability & Resource Exhaustion (Medium–High)
- **Risk:**
  - In-process `BackgroundTasks` drop in-flight ingestion jobs on crash/redeploy, leaving documents stuck in `pending`/`processing` with no recovery job or retry button.
  - CPU-intensive `RapidOCR` runs inside the FastAPI worker pool; uploading several large scanned PDFs concurrently can starve API latency or exhaust memory (uploads are also read fully into memory via `await file.read()`).
  - Local disk storage breaks under multi-replica horizontal scaling, and `delete_document` silently ignores filesystem deletion failures.
  - No rate limiting on `/auth/*`, `/documents/upload`, or `/chat` leaves local Ollama and disk space vulnerable to abuse or accidental request storms.

### 5. Configuration & Secret Hygiene Drift (Medium)
- **Risk:**
  - `docker-compose.yml` configures the backend healthcheck at `http://localhost:8000/health`, whereas the health router is mounted at `/api/v1/health`, causing Docker to report the container as unhealthy.
  - `frontend/.env.example` sets `NEXT_PUBLIC_API_URL=http://localhost:8000/api` (missing `/v1`), whereas `src/lib/axios.ts` defaults to `http://localhost:8000/api/v1`.
  - `backend/.env.example` should never contain live third-party database credentials — replace any real connection strings in example templates with local placeholders and rotate exposed credentials immediately.
