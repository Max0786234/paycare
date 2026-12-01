# Deploying PayCare to Azure (as deployed)

**Live:** https://paycare.icymushroom-5b78a71a.uaenorth.azurecontainerapps.io

| Piece | Choice | Cost |
|---|---|---|
| App | Azure Container Apps, **Consumption** environment `paycare-env`, app `paycare`, UAE North, 1 vCPU / 2 GiB, **min 0 / max 1 replicas** (scales to zero) | ≈ $0 at demo traffic (within the free monthly grant) |
| Registry | `paycareacr4684`, ACR Basic, in `paycare-rg` | ≈ $5 / month |
| Database | **Neon** free-tier Postgres (Frankfurt), external | $0 |
| LLM | Groq API (`openai/gpt-oss-120b` text, `qwen/qwen3.8-27b` vision) | free tier |

Everything lives in **`paycare-rg`**, separate from any other project in the subscription.

## Update / redeploy
Azure for Students blocks ACR Tasks (`az acr build`), so build locally and push:
```powershell
docker build -t paycareacr4684.azurecr.io/paycare:vN .
az acr login -n paycareacr4684
docker push paycareacr4684.azurecr.io/paycare:vN
backend\.venv\Scripts\python scripts\deploy_azure.py --image paycare:vN
```
`scripts/deploy_azure.py` reads `.env` (git-ignored) and passes the database URL and LLM key as **Container Apps secrets**; it never prints them.

On Windows `az` is a batch file, so secret values must not contain `& | < > ^ %`. For Neon, drop `&channel_binding=require` from the URL; `sslmode=require` still enforces TLS.

`.env` keys used: `AZURE_RG`, `AZURE_ACR`, `AZURE_DATABASE_URL` (`postgresql+psycopg://…?sslmode=require`), `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_API_KEY`, `EXTRACT_TEXT_MODEL`, `EXTRACT_VISION_MODEL`.

## Startup behaviour
The container runs `alembic upgrade head`, then `python -m paycare.seed --if-empty`, then uvicorn. A brand-new database gets the schema and the demo baseline automatically.

## Before a demo or rehearsal
1. Open the URL about a minute early. With min 0 replicas, the first request after ~5 min idle waits roughly 20–60 s for a cold start.
2. Reset to the baseline: **Policies → Administration → Reset demo environment** (act as System Administrator), or
   `Invoke-RestMethod -Method Post <url>/api/admin/reset -Headers @{'X-Demo-Role'='admin'} -ContentType 'application/json' -Body '{"confirm":"RESET"}'`
3. Smoke test from Docker (no local browser needed):
   `docker run --rm -v ${PWD}/frontend:/work -w /work -e BASE_URL=<url> mcr.microsoft.com/playwright:v1.52.0-noble npx playwright test`
   This submits H1, so reset again afterwards.

## Notes
- Scale-to-zero and the background worker: an upload wakes the replica, and the worker processes jobs while the replica is alive. Jobs live in Postgres, so a scale-down mid-job is recovered by the reaper on the next start (interrupted run → retried as a new run).
- Groq free tier: about 2 scans per minute for the vision model. The client waits the provider-stated time, so scans can take up to about 100 s under load. Text PDFs take about 3–4 s.
- Verified 2026-12-01: `/api/health` ok, `/api/meta` reports Groq configured and OCR available, and the Playwright smoke test passes (happy path approved in about 25 s).
