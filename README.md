# MarketMind AI

AI-powered marketing intelligence platform (monorepo).

## Module status

| Module | Status |
|---|---|
| 1. Opportunity Detection | Complete: engine, API, UI at `/opportunities`, tests. See `backend/docs/MODULE_1_OPPORTUNITY_DETECTION.md`. |
| 2. Failure Detection | Complete: engine, API, UI at `/failures`, tests. See `backend/docs/MODULE_2_FAILURE_DETECTION.md`. |
| 3. AI Chatbot | Complete: grounded rules engine, optional LLM (Anthropic, OpenAI-compatible or local), UI at `/chat`, tests. See `backend/docs/MODULE_3_CHATBOT.md`. |

Try the modules: start the stack, open http://localhost:5173/opportunities, /failures or /chat, click **Try with sample data**
(or upload `sample_data/sample_marketing_data.csv`, `sample_data/marketmind_sme_2_years.csv`, or CSV datasets up to **30 GiB** / `MAX_UPLOAD_MB=30720`). Data loaded on one page is shared across all pages via `dataset_id`.
The chatbot works without any API key; set `LLM_PROVIDER` etc. in `backend/.env` to let an LLM write the answers.
Regenerate the sample with `python -m scripts.generate_sample_data` in `backend/`.

## Quick start

```bash
cp .env.example .env
docker compose up --build        # API on :8001 (configurable via BACKEND_PORT), Postgres on :5433
cd frontend && npm install && npm run dev   # UI on :5173 (or :5174 if 5173 is busy)
```

- API docs: http://localhost:8001/docs
- Health:   http://localhost:8001/api/v1/health

The Vite dev server automatically proxies `/api` to `BACKEND_PORT` from root `.env` (default `http://localhost:8001`), or `VITE_PROXY_TARGET` if set.

## Large CSV uploads (up to 30 GiB)

- Files up to 32 MiB use streaming single-request ingest (`POST /api/v1/marketing/ingest`).
- Larger files automatically use chunked, resumable uploads (`POST /api/v1/uploads/init`, `PUT /api/v1/uploads/{id}/chunks/{index}`, `POST /api/v1/uploads/{id}/complete`) with 16 MiB chunks (configurable up to 64 MiB), retry logic, duplicate-chunk protection, disk-space checks, and out-of-core DuckDB background processing.
- Uploaded files and temporary processing spill files live in persistent Docker volumes (`marketmind_data` and `marketmind_tmp`) so datasets survive container restarts.

## Backend without Docker

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env              # point DATABASE_URL at your Postgres
alembic upgrade head
uvicorn app.main:app --reload --port 8000 --timeout-keep-alive 300
```

## Database

Schema, migration workflow and secure query rules: [backend/docs/DATABASE.md](backend/docs/DATABASE.md).

```bash
docker compose exec backend python -m scripts.seed_dev   # prints a demo business id
```

## New migration

```bash
cd backend
alembic revision --autogenerate -m "describe change"
alembic upgrade head
```
