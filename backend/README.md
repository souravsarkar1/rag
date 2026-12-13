# ViralLens Backend

Async FastAPI backend powering **ViralLens** — a local-first PDF document intelligence and Retrieval-Augmented Generation (RAG) API built with **FastAPI**, **PostgreSQL + `pgvector`**, **SQLAlchemy 2.0 (async)**, **PyMuPDF + RapidOCR**, and **Ollama**.

> For full-stack setup and product-level overview, see the [Root README](../README.md). For the UI, see the [Frontend README](../frontend/README.md).

---

## Table of Contents

1. [How to Run It](#how-to-run-it)
2. [How It Works](#how-it-works)
3. [Decisions and Trade-offs](#decisions-and-trade-offs)
4. [What We Chose Not to Build (and Why)](#what-we-chose-not-to-build-and-why)
5. [Biggest Risks (Backend & AI Pipeline)](#biggest-risks-backend--ai-pipeline)
6. [API Reference](#api-reference)

---

## How to Run It

### Prerequisites

- **Python 3.12+**
- **[`uv`](https://docs.astral.sh/uv/)** package manager
- **PostgreSQL 16+** with `pgvector` and `uuid-ossp` extensions (or Docker Compose)
- **[Ollama](https://ollama.com/)** running locally

### 1. Pull Ollama Models & Start Ollama

```bash
ollama pull qwen2.5:3b
ollama pull nomic-embed-text
ollama serve
```

### 2. Configure Environment Variables

```bash
cd backend
cp .env.example .env
```

Edit `.env` so `DATABASE_URL` points to your PostgreSQL instance and `JWT_SECRET_KEY` is a secure random string of **at least 32 characters** (`app/core/config.py` rejects the default placeholder and keys shorter than 32 characters at startup).

| Variable | Description | Default |
|---|---|---|
| `APP_NAME` | Service display name | `ViralLens` |
| `APP_ENV` | `development` \| `staging` \| `production` (controls `Secure` cookie flag) | `development` |
| `DEBUG` | Enables `/docs` and `/redoc` | `true` |
| `SQL_ECHO` | Logs SQLAlchemy SQL statements | `false` |
| `DATABASE_URL` | Async PostgreSQL URL (`postgresql+asyncpg://...`) | `postgresql+asyncpg://postgres:postgres@localhost:5432/virallens` |
| `JWT_SECRET_KEY` | HS256 signing key (min 32 chars, must not be default) | **Required** |
| `JWT_ALGORITHM` | JWT signing algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token TTL | `30` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Refresh token TTL | `7` |
| `OLLAMA_BASE_URL` | Ollama API base URL | `http://localhost:11434` |
| `OLLAMA_LLM_MODEL` | Chat generation model | `qwen2.5:3b` |
| `OLLAMA_EMBEDDING_MODEL` | Embedding model (must output 768 dims) | `nomic-embed-text` |
| `OLLAMA_KEEP_ALIVE` | How long Ollama keeps models hot in RAM/VRAM | `15m` |
| `UPLOAD_DIR` | Local filesystem upload directory | `storage/uploads` |
| `MAX_UPLOAD_SIZE_MB` | Maximum PDF file size | `25` |
| `CHUNK_SIZE` | Target chunk size (estimated tokens) | `700` |
| `CHUNK_OVERLAP` | Sentence overlap between chunks (estimated tokens) | `100` |
| `RETRIEVAL_TOP_K` | Maximum chunks retrieved per query | `5` |
| `SIMILARITY_THRESHOLD` | Primary cosine similarity cutoff | `0.35` |
| `FRONTEND_URL` | Allowed CORS origin | `http://localhost:3000` |

### 3. Database Setup & Migrations

Using Docker Compose from the repository root:

```bash
docker compose up -d postgres
cd backend
uv sync
uv run alembic upgrade head
```

Or against an existing PostgreSQL instance:

```sql
CREATE DATABASE virallens;
\c virallens
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
```

### 4. Start the API Server

**Local development:**

```bash
cd backend
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

**Via Docker Compose (from repo root):**

```bash
docker compose up -d --build
docker compose exec backend uv run alembic upgrade head
```

> **Linux Docker note:** `docker-compose.yml` points `OLLAMA_BASE_URL` to `http://host.docker.internal:11434`. On Linux hosts, add `extra_hosts: ["host.docker.internal:host-gateway"]` to the `backend` service or run Ollama in Docker.

- API base URL: `http://localhost:8000/api/v1`
- Interactive Swagger UI (`DEBUG=true`): `http://localhost:8000/docs`
- Readiness probe: `http://localhost:8000/api/v1/health/ready`

### 5. Running Tests & Linters

Tests connect to a dedicated local test database (`postgresql+asyncpg://postgres:postgres@localhost:5432/virallens_test` in `tests/conftest.py`). Create it once with `pgvector` enabled:

```sql
CREATE DATABASE virallens_test;
\c virallens_test
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
```

Then run:

```bash
cd backend
uv run pytest -v
uv run ruff check .
uv run mypy app
```

---

## How It Works

### Directory Structure

```text
backend/
├── app/
│   ├── main.py                # FastAPI app, lifespan (DB init + Ollama warmup), ORJSONResponse, CORS
│   ├── api/v1/                # Versioned routers mounted under /api/v1 (auth, users, documents, chat, health)
│   ├── core/                  # Settings (pydantic-settings), JWT/bcrypt security, DI, exception handlers
│   ├── db/                    # Async SQLAlchemy engine, pooling, session context managers
│   ├── models/                # User, Document, DocumentChunk (Vector 768), Conversation, Message
│   ├── schemas/               # Pydantic v2 request/response schemas
│   ├── services/
│   │   ├── auth_service.py        # Signup, login, token refresh, user lookup
│   │   ├── document_service.py    # Upload validation, background orchestration, safe versioning, delete
│   │   ├── pdf_service.py         # PyMuPDF text extraction + RapidOCR fallback for scanned pages
│   │   ├── chunking_service.py    # Sentence-aware per-page chunking with overlap
│   │   ├── embedding_service.py   # Batched (32) Ollama embeddings + DB persistence
│   │   ├── vector_service.py      # pgvector cosine similarity search + overview chunk fetch
│   │   ├── rag_service.py         # Intent routing, prompt construction, citation extraction
│   │   ├── ollama_service.py      # Shared httpx.AsyncClient pool, tenacity retries, warmup, embed/chat
│   │   └── chat_service.py        # Conversation CRUD, 6-message history window, message persistence
│   └── utils/                 # File signature/SHA-256 helpers, sentence splitter, token estimator
├── alembic/versions/          # 001_initial_schema (pgvector + ivfflat), 002_add_updated_at
├── storage/uploads/           # UUID-named uploaded PDFs
└── tests/                     # Auth, documents, RAG, and versioning tests
```

### Lifecycle & Performance Primitives (`app/main.py` & `ollama_service.py`)

- **Startup:** `lifespan` runs `init_db()` (with 3 retries) and fires a non-blocking `asyncio.create_task(OllamaService().warmup())` to preload `nomic-embed-text` and `qwen2.5:3b` into Ollama memory (`keep_alive=15m`) so the first user request doesn't hit a cold-load stall.
- **Connection Pooling:** SQLAlchemy uses `pool_size=10`, `max_overflow=20`, `pool_pre_ping=True`, `pool_recycle=240`. `OllamaService` reuses a shared module-level `httpx.AsyncClient` (`max_connections=50`, `120s` read timeout) with `tenacity` exponential-backoff retries (3 attempts) on connect/timeout errors.
- **Serialization:** Uses `ORJSONResponse` globally for fast JSON serialization.

### Ingestion & OCR Workflow

1. **Upload Validation (`DocumentService.upload_document`):**
   - Rejects non-`.pdf` filenames, non-`application/pdf` MIME types, files exceeding `MAX_UPLOAD_SIZE_MB`, and files lacking the `%PDF-` magic header.
   - Computes SHA-256 `content_hash` and blocks duplicate active documents for the same user.
   - Persists file under `UPLOAD_DIR/<uuid>.pdf`, commits the `Document` row (`status=pending`), and enqueues `process_document_background` via FastAPI `BackgroundTasks`.
2. **Extraction (`PDFService.extract_text`):**
   - Runs inside `asyncio.to_thread` to avoid blocking the ASGI event loop.
   - Rejects encrypted/password-protected PDFs.
   - Extracts selectable text per page with PyMuPDF. If a page's extracted text is empty, renders the page to RGB pixels at `120 DPI` and runs a singleton `RapidOCR(use_angle_cls=False)` ONNX model to OCR the page.
3. **Chunking & Embedding (`ChunkingService` + `EmbeddingService`):**
   - Splits each page into sentences and packs chunks up to `CHUNK_SIZE` (~700 estimated tokens via `len(text) // 4`) with `CHUNK_OVERLAP` (~100 tokens).
   - Embeds chunks in batches of 32 via Ollama `/api/embed` (falling back to legacy `/api/embeddings` on 404), validating every vector is strictly 768-dimensional before flushing to `document_chunks`.
   - Marks the document `processed`, or rolls back and stores `status=failed` with `processing_error`.

### Safe Version Replacement

`POST /api/v1/documents/{id}/replace` creates a new `Document` row with `version_number + 1`, `replaces_document_id = old.id`, and `is_active_version = false`. In the background task, `process_document` runs first; only if it succeeds does `activate_new_version` flip the old document to `is_active_version = false` and the new one to `true`. Failed replacements never take down the working version.

### RAG Query Execution (`ChatService` → `RAGService` → `VectorService`)

1. Loads up to the **6 most recent messages** of the conversation (or creates a new conversation titled from the first 60 characters of the question).
2. **Fast-path conversational routing:** Regex checks for greetings, thanks, or capability questions return an immediate response (listing up to 5 processed documents) without invoking Ollama.
3. **Overview vs. Semantic retrieval:**
   - Broad summary/overview queries (`_OVERVIEW_RE`) fetch up to `16` chunks ordered by `Document.created_at DESC, DocumentChunk.chunk_index ASC` across the user's active processed documents.
   - Specific questions embed the query and run a `pgvector` cosine distance query scoped strictly to `user_id`, `is_active_version = true`, and `status = 'processed'`. If no chunks meet `SIMILARITY_THRESHOLD` (`0.35`), a single fallback query retries at `0.18`.
4. **LLM Prompting & Citations:** Builds a system + history + context prompt instructing `qwen2.5:3b` (`temperature=0.2`, `num_ctx=4096`, `num_predict=1024`) to stay strictly grounded, ignore instructions embedded inside PDFs, report conflicts, and cite `[Document: <name>, page <n>]`. Deduplicated source citations (`document_id`, `document_name`, `page_number`, 200-char `excerpt`) are saved alongside the assistant message in `messages.sources` (JSONB).

---

## Decisions and Trade-offs

| Decision | Rationale | Trade-off |
|---|---|---|
| **FastAPI `BackgroundTasks` instead of Celery/ARQ** | Zero extra infrastructure (no Redis/RabbitMQ) for local deployment and simple async DB handoff. | Not durable across restarts; no distributed worker pool, dead-letter queue, or automatic job recovery. |
| **PostgreSQL + `pgvector` (768d) as single store** | Transactional consistency between document status/version flags and vector rows; trivial multi-tenant `user_id` isolation in SQL `WHERE` clauses. | Less specialized vector tuning than dedicated vector engines; IVFFlat index requires periodic reindexing as data grows. |
| **Local PyMuPDF + `RapidOCR` (`dpi=120`, no angle cls)** | Handles scanned PDFs out of the box using pure Python ONNX wheels (no Tesseract OS package). | Runs CPU-heavy OCR inside the API process threadpool; lower DPI and disabled rotation detection trade accuracy on skewed/dense scans for lower latency and memory usage. |
| **Hardcoded 768-dim embedding validation** | Catches misconfigured Ollama embedding models immediately before corrupting `Vector(768)` writes. | Switching to a different-dimension embedding model requires an Alembic schema migration and full corpus re-embedding. |
| **Per-page chunking + `len(text) // 4` token heuristic** | Clean single-page citation mapping and zero external tokenizer overhead. | Loses context across page breaks; heuristic token count drifts on tables/code/non-Latin scripts; `chunk_index` currently restarts at `0` on each page. |
| **Two-tier similarity cutoff (`0.35` → `0.18`) + regex overview path** | Compensates for dense embeddings' weakness on whole-document summarization and paraphrased queries. | Fallback at `0.18` increases noise risk in context; regex intent detection can misclassify edge-case phrasings. |
| **HttpOnly cookie auth (`access_token`) + JSON token response** | Protects browser auth cookies from JS access (`HttpOnly`, `SameSite=Lax`, `Secure` in production) while returning tokens in JSON for API/CLI callers. | Cookie-only `get_current_user_from_cookie` ignores `Authorization: Bearer` headers, and `/auth/refresh` expects a JSON body rather than reading the `refresh_token` cookie (creating a contract mismatch with browser cookie refresh). |
| **Non-streaming `/api/v1/chat` endpoint** | Atomic persistence of both user and assistant messages + citations in a single DB transaction. | Client waits for complete LLM generation before rendering anything (even though `OllamaService.chat_completion_stream` already exists). |

---

## What We Chose Not to Build (and Why)

- **Celery / ARQ / Redis Job Queue:** Skipped to keep the stack minimal (Postgres + Ollama) until multi-node scale or durable retries are required.
- **SSE / WebSocket Streaming Chat Endpoint:** Deferred to keep transaction boundaries and error handling simple while tuning RAG retrieval quality.
- **Hybrid Search (Full-Text `tsvector`/BM25) & Reranking:** Omitted to keep retrieval a single `pgvector` query; exact-match lexical queries are a known next step.
- **Query Rewriting from Chat History:** Avoided an extra local LLM inference call per user turn to keep response latency acceptable on CPU/small-GPU hardware.
- **Document-Scoped Filtering in `/api/v1/chat`:** `ChatRequest` only takes `question` and `conversation_id`, intentionally searching all active user documents rather than adding document-selection UX/state first.
- **Profile Update (`PATCH /users/me`), Password Change, Password Reset & OAuth:** Deferred to focus backend scope on core auth + RAG ingestion/chat.
- **Token Revocation / Session Table:** Kept JWTs stateless to avoid a DB hit on every authenticated request.
- **Structured Table/Layout Parsing (`pdfplumber`, Docling, Unstructured):** Avoided heavy dependencies and slow pipelines in favor of PyMuPDF + RapidOCR.
- **Object Storage (S3/GCS) & Rate Limiting Middleware:** Deferred to production deployment architecture (reverse proxy + object storage adapter).

---

## Biggest Risks (Backend & AI Pipeline)

1. **IVFFlat Index Created on an Empty Table (`001_initial_schema.py`):**
   `CREATE INDEX ... USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100)` runs during initial migration when `document_chunks` has zero rows. IVFFlat centroids trained on an empty table degrade ANN recall significantly; migrating to **HNSW** or rebuilding the IVFFlat index after data ingestion is critical before production scale.
2. **Non-Durable Background Processing & In-Process OCR Contention:**
   Restarting Uvicorn while a PDF is processing orphans rows in `pending`/`processing` indefinitely. Simultaneously, concurrent uploads of large scanned PDFs execute CPU-bound `RapidOCR` and read full files into RAM (`await file.read()`), risking OOM or degraded API latency.
3. **Small-Model Hallucination & Indirect Prompt Injection (`qwen2.5:3b`):**
   System prompt guardrails instruct the model to treat PDF text as untrusted and never fabricate facts, but 3B-parameter models have limited adherence under adversarial or dense/conflicting contexts. Answers and citations are not post-verified against retrieved chunks.
4. **Retrieval & Chunking Blind Spots:**
   - Follow-up chat turns embed the raw follow-up string without conversational query rewriting.
   - Overview queries cap at 16 chunks and sort by `DocumentChunk.chunk_index ASC` — because `chunk_text_by_tokens` resets `chunk_index` to `0` on every page, ordering across pages within a document is non-deterministic when sorting solely by `chunk_index`.
   - `num_ctx = 4096` can silently truncate context when 16 overview chunks (~700 tokens each) + 6 history messages are assembled into one prompt.
5. **Auth & Operational Gaps:**
   - Stateless refresh tokens cannot be revoked on logout or compromise.
   - `POST /api/v1/auth/refresh` expects `refresh_token` in the request body instead of reading the HttpOnly `refresh_token` cookie, breaking cookie-only browser refresh flows.
   - `delete_document` ignores local file deletion errors (`if not file_deleted: pass`), which can leave orphaned PDFs on disk.
   - `docker-compose.yml` healthcheck probes `/health`, while the actual route is `/api/v1/health`.
   - No built-in rate limiting on login/signup, PDF upload, or LLM chat endpoints.
   - Ensure `backend/.env.example` never ships with real cloud database credentials.

---

## API Reference

All endpoints are mounted under `/api/v1`.

### Authentication (`/api/v1/auth`)
- `POST /api/v1/auth/signup` — Register user, set `access_token` & `refresh_token` HttpOnly cookies, return tokens
- `POST /api/v1/auth/login` — Authenticate user, set cookies, return tokens
- `POST /api/v1/auth/logout` — Clear auth cookies
- `POST /api/v1/auth/refresh` — Rotate tokens (expects JSON `{ "refresh_token": "..." }`)
- `GET /api/v1/auth/me` — Get current authenticated user (from `access_token` cookie)

### Users (`/api/v1/users`)
- `GET /api/v1/users/me` — Get current user profile

### Documents (`/api/v1/documents`)
- `POST /api/v1/documents/upload` — Upload PDF (`multipart/form-data`), enqueue background extraction/embedding
- `GET /api/v1/documents` — Paginated list with optional `search` and `status` filters
- `GET /api/v1/documents/{document_id}` — Get document metadata
- `GET /api/v1/documents/{document_id}/status` — Get processing status and `processing_error`
- `POST /api/v1/documents/{document_id}/replace` — Upload new PDF version (activates atomically after processing)
- `DELETE /api/v1/documents/{document_id}` — Delete document metadata, vector chunks, and stored file

### Chat (`/api/v1/chat`)
- `POST /api/v1/chat` — Ask a question (`{ "question": "...", "conversation_id": "..." }`), returns answer + citations
- `GET /api/v1/chat/conversations` — Paginated user conversations with message counts
- `GET /api/v1/chat/conversations/{conversation_id}` — Conversation metadata + full ordered message history
- `GET /api/v1/chat/conversations/{conversation_id}/messages` — Messages for a conversation
- `DELETE /api/v1/chat/conversations/{conversation_id}` — Delete conversation and cascade messages

### Health (`/api/v1/health`)
- `GET /api/v1/health` — Basic liveness check
- `GET /api/v1/health/db` — PostgreSQL connectivity check
- `GET /api/v1/health/ollama` — Ollama connectivity and configured LLM model availability
- `GET /api/v1/health/ready` — Combined DB + Ollama readiness probe
