# PayCare


**Principle:** AI extracts and interprets. Deterministic rules validate and decide. Humans handle exceptions and authorise invoices.

## Documentation
- [docs/01-ARCHITECTURE.md](docs/01-ARCHITECTURE.md): authoritative architecture, including restart-safe jobs, evidence levels, reservations, GST labelling and immutability
- [docs/02-SCHEMA.md](docs/02-SCHEMA.md): generated database reference

## Status
| Phase | State |
|---|---|
| P0 Analysis | ✅ approved |
| P1 Foundation | ✅ awaiting review |
| P2 Synthetic data | ⏳ next |

## Local setup (Windows / PowerShell)

Prerequisites: Docker Desktop, Python 3.12, Node 20+.

```powershell
copy .env.example .env                       # fill HF_TOKEN later (Phase 4)
docker compose up -d db                      # Postgres 16 on localhost:5433

cd backend
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\alembic upgrade head           # schema + integrity triggers
.venv\Scripts\python -m pytest               # test suite (uses paycare_test DB)
.venv\Scripts\python -m uvicorn paycare.main:app --reload --port 8000

cd ..\frontend
npm install
npm run dev                                  # http://localhost:5173 (proxies /api to :8000)
npm run build                                # outputs to backend/static, served by FastAPI
```

Regenerate the schema doc after a migration: `.venv\Scripts\python scripts\gen_schema_doc.py`.
