# Deploying PayCare to Azure

Target: **Azure Container Apps** (one container: API + worker + SPA) + **Azure Database for PostgreSQL – Flexible Server**. The image is built in the cloud with **Azure Container Registry** tasks, so no local `docker push` is needed.

> Replace `<…>` values with your own.

## 0. Prerequisites
- Azure CLI logged in: `az login`, then `az account set --subscription <subscription-id>`
- Extensions: `az extension add --name containerapp --upgrade`
- A Hugging Face token with *Make calls to Inference Providers* permission, and the chosen model IDs.

## 1. Resource group, registry, database
```powershell
$RG="paycare-rg"; $LOC="centralindia"; $ACR="paycareacr$((Get-Random -Max 9999))"
$PG="paycare-pg-$((Get-Random -Max 9999))"; $PGPASS="<strong-password>"

az group create -n $RG -l $LOC
az acr create -g $RG -n $ACR --sku Basic --admin-enabled true

az postgres flexible-server create -g $RG -n $PG -l $LOC `
  --tier Burstable --sku-name Standard_B1ms --version 16 --storage-size 32 `
  --admin-user paycare --admin-password $PGPASS --public-access 0.0.0.0
az postgres flexible-server db create -g $RG -s $PG -d paycare
```
`--public-access 0.0.0.0` allows Azure services only. Add your IP with `az postgres flexible-server firewall-rule create` if you want to connect locally.

Connection string (SSL is required on Flexible Server):
```
postgresql+psycopg://paycare:<password>@<pg-name>.postgres.database.azure.com:5432/paycare?sslmode=require
```

## 2. Build the image in ACR
```powershell
az acr build -r $ACR -t paycare:v1 .
```
The image runs `alembic upgrade head` on start, then serves on port 8000. It includes Tesseract (the independent OCR check for scans).

## 3. Container Apps environment and app
```powershell
az containerapp env create -g $RG -n paycare-env -l $LOC

az containerapp create -g $RG -n paycare --environment paycare-env `
  --image "$ACR.azurecr.io/paycare:v1" --registry-server "$ACR.azurecr.io" `
  --target-port 8000 --ingress external `
  --min-replicas 1 --max-replicas 1 --cpu 1.0 --memory 2.0Gi `
  --secrets db-url="<connection-string>" hf-token="<hf_token>" `
  --env-vars DATABASE_URL=secretref:db-url HF_TOKEN=secretref:hf-token `
             EXTRACT_TEXT_MODEL="<text-model-id>" EXTRACT_VISION_MODEL="<vision-model-id>" WORKER_ENABLED=true
```
- **min-replicas 1** means no cold start during the live demo. The worker lives in this replica.
- Scaling past 1 replica is safe for the job queue (`FOR UPDATE SKIP LOCKED` plus leases) and for live updates (SSE polls Postgres). One replica is enough for the demo.
- Restarts and revision swaps are handled by the reaper. An interrupted run is marked `interrupted` and retried as a new run (docs/01-ARCHITECTURE.md §3).

Health probe (recommended): HTTP GET `/api/health` on port 8000.

## 4. Seed the demo baseline (once, and before each rehearsal)
```powershell
az containerapp exec -g $RG -n paycare --command "python -m paycare.seed --reset"
```
Alternatively, use **Policies → Administration → Reset demo environment** in the UI, acting as System Administrator.

## 5. Verify
```powershell
$URL = az containerapp show -g $RG -n paycare --query properties.configuration.ingress.fqdn -o tsv
curl "https://$URL/api/health"   # {"status":"ok","database":true,"schema_revision":"0002",...}
curl "https://$URL/api/meta"     # capabilities.llm_configured=true, ocr_available=true
```
Then run the demo script: Invoices → Demo scenarios → Happy path → Submit.

## 6. Updating
```powershell
az acr build -r $ACR -t paycare:v2 .
az containerapp update -g $RG -n paycare --image "$ACR.azurecr.io/paycare:v2"
```

## Notes and limits
- PDFs, page images and evidence crops are stored in Postgres (`bytea`), so redeploys never lose documents. Azure Blob storage is a possible later extension behind the existing storage fields.
- Costs depend on region and tier. Check the Azure pricing calculator for Container Apps (1 always-on replica), PostgreSQL Flexible Server B1ms and ACR Basic. Stop the Postgres server between rehearsals to save cost (`az postgres flexible-server stop`).
- No GST/IRP or other external verification is configured or claimed.
