# Django RAG API

## What is this?

Ever wished you could just *ask questions* about a long PDF or report instead of reading the whole thing? That's exactly what this does.

You upload a document, and the system reads it, breaks it into small pieces, and stores those pieces as searchable vectors. Then when you ask a question in plain English, it finds the most relevant pieces from your document and feeds them to GPT to generate a proper answer — along with the exact source text it used, so you can verify it's not making things up.

That's RAG — **Retrieval Augmented Generation**. Instead of the AI guessing from its training data, it actually reads *your* document first.

---

## Real world use cases

- Upload a legal contract → ask "what are the termination clauses?"
- Upload a research paper → ask "what were the key findings?"
- Upload a company policy doc → ask "how many sick days do I get?"
- Upload multiple reports → chat across all of them at once

---

## How it works (the full flow)

```
You upload a file
       │
       ▼
Django saves it + creates a DB record (status: PENDING)
       │
       ▼
Celery picks it up in the background
       │
       ├── LangChain reads the file (PDF / DOCX / TXT)
       ├── Splits it into overlapping chunks (~1000 chars each)
       ├── OpenAI converts each chunk into a vector (numbers that capture meaning)
       └── Vectors saved to ChromaDB (status flips to: INDEXED)

You ask a question
       │
       ▼
ChromaDB finds the 4 most relevant chunks from your document
       │
       ▼
LangChain sends: chunks + your question + conversation history → GPT-4o-mini
       │
       ▼
You get back: the answer + exact source passages used
```

The key thing here is **conversation history** — if you ask "what did you mean by that?" in a follow-up, it actually knows what "that" refers to. Each chat session keeps its own memory.

---

## Stack

| | |
|--|--|
| **Django 5.1 + DRF** | the API layer |
| **LangChain 0.3** | orchestrates the RAG pipeline |
| **OpenAI** | embeddings (`text-embedding-3-small`) + chat (`gpt-4o-mini`) |
| **ChromaDB** | stores and searches the vectors locally |
| **Celery + Redis** | processes documents in the background so uploads are instant |
| **SQLite / Postgres** | stores documents, sessions, and chat history |

---

## Project structure

```
django_rag/
├── config/
│   ├── settings.py          # single settings file, env vars handle dev vs prod
│   ├── urls.py
│   ├── wsgi.py
│   └── asgi.py
├── apps/
│   ├── core/
│   │   ├── exceptions.py    # custom errors + consistent JSON error responses
│   │   └── views.py         # health check endpoint
│   └── rag/
│       ├── models.py        # Document, DocumentChunk, ChatSession, ChatMessage
│       ├── serializers.py
│       ├── views.py
│       ├── urls.py
│       ├── admin.py
│       ├── tasks.py         # Celery task for async document processing
│       └── services/
│           ├── document_processor.py   # load → chunk → embed → store
│           ├── vector_store.py         # ChromaDB wrapper
│           ├── retriever.py            # fetches relevant chunks
│           └── rag_chain.py            # LangChain chain + session memory
├── requirements.txt
├── .env.example
└── manage.py
```

---

## Getting started

You need Python 3.11+, Redis, and an OpenAI API key.

```bash
cd django_rag
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Set up your env file:

```bash
cp .env.example .env
```

Open `.env` and set these two at minimum — everything else has defaults:

```env
SECRET_KEY=<generate: python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())">
OPENAI_API_KEY=sk-...
```

Then:

```bash
python manage.py migrate
python manage.py runserver
```

In a second terminal (for background document processing):

```bash
redis-server &
celery -A config worker --loglevel=info
```

---

## Authentication

The API uses JWT. Get a token pair at `/api/token/` and pass the access token as a `Bearer` header on every request (except `/api/v1/health/` which is open).

```bash
curl -X POST http://localhost:8000/api/token/ \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "your-password"}'
# → {"access": "eyJ...", "refresh": "eyJ..."}

# Use it:
curl -H "Authorization: Bearer <access_token>" http://localhost:8000/api/v1/documents/
```

Access tokens expire after 1 hour. Refresh with `POST /api/token/refresh/`.

---

## API endpoints

All under `/api/v1/` — require `Authorization: Bearer <token>` except health.

| Method | Endpoint | What it does |
|--------|----------|--------------|
| `GET` | `/health/` | liveness probe — no auth required |
| `POST` | `/documents/` | upload a file |
| `GET` | `/documents/` | list your documents |
| `GET` | `/documents/{id}/` | check indexing status |
| `DELETE` | `/documents/{id}/` | delete file + vectors |
| `POST` | `/chat/sessions/` | start a new conversation |
| `GET` | `/chat/sessions/` | list your conversations |
| `POST` | `/chat/sessions/{id}/messages/` | ask a question |
| `GET` | `/chat/sessions/{id}/messages/` | get conversation history |

---

## Quick test (copy-paste ready)

```bash
# 0. create a superuser, then get a token
python manage.py createsuperuser --username admin --email admin@example.com
TOKEN=$(curl -s -X POST http://localhost:8000/api/token/ \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"<your-password>"}' | python -c "import sys,json; print(json.load(sys.stdin)['access'])")

# 1. health check (no auth needed)
curl http://localhost:8000/api/v1/health/

# 2. upload a test doc
echo "Machine learning is a subset of AI. Deep learning uses neural networks." > /tmp/test.txt
curl -X POST http://localhost:8000/api/v1/documents/ \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@/tmp/test.txt" -F "title=ML Basics"

# 3. check it's indexed (grab the id from step 2)
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/documents/<doc-id>/

# 4. create a chat session
curl -X POST http://localhost:8000/api/v1/chat/sessions/ \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"title": "test"}'

# 5. ask a question (use doc-id and session-id from above)
curl -X POST http://localhost:8000/api/v1/chat/sessions/<session-id>/messages/ \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question": "What is deep learning?", "document_ids": ["<doc-id>"]}'
```

If step 5 gives you an answer with `sources`, the whole pipeline is working.

---

## Environment variables

| Variable | Required | Default | Notes |
|----------|----------|---------|-------|
| `SECRET_KEY` | yes | — | keep this secret |
| `OPENAI_API_KEY` | yes | — | for embeddings + chat |
| `DEBUG` | no | `False` | set `True` locally |
| `DATABASE_URL` | no | SQLite | use Postgres in prod |
| `CELERY_BROKER_URL` | no | `redis://localhost:6379/0` | |
| `CHROMA_PERSIST_DIR` | no | `./chroma_data` | where vectors are saved |
| `CHUNK_SIZE` | no | `1000` | chars per chunk |
| `CHUNK_OVERLAP` | no | `200` | overlap between chunks |
| `RETRIEVER_K` | no | `4` | chunks retrieved per query |
| `SENTRY_DSN` | no | — | error tracking, prod only |

---

## Docker

Spins up Django + Postgres + Redis + Celery worker in one command:

```bash
cp .env.example .env   # fill in SECRET_KEY and OPENAI_API_KEY
docker compose up --build
```

## Production deploy (without Docker)

```bash
export SECRET_KEY=<strong-key>
export OPENAI_API_KEY=sk-...
export DATABASE_URL=postgresql://user:pass@host:5432/django_rag
export ALLOWED_HOSTS=yourdomain.com
export DEBUG=False

python manage.py collectstatic --noinput
python manage.py migrate
gunicorn config.wsgi:application --workers 4 --bind 0.0.0.0:8000

# in a separate process
celery -A config worker --loglevel=info --concurrency 4
```

---

## Code quality

```bash
ruff check .        # lint
ruff format .       # format
mypy apps/          # type check
```

> **Note on IDE warnings:** Pylance may show "import not resolved" for `langchain`, `chromadb` etc. if packages aren't installed yet in your Python environment. Run `pip install -r requirements.txt` and they go away — the code is fine.
