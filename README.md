# ReturnLedger R1 — seller operations pilot

Python / FastAPI / SQLAlchemy / PostgreSQL on Railway. Independent of MYRAA. Built from the structure of real Myntra and Elites exports. This is a testing release, not a certified financial or SPF filing system.

## Run locally (Windows PowerShell)
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:DEMO_MODE='1' # localhost only, never Railway
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8080
```
Open http://127.0.0.1:8080. Import your private original ZIP via Import centre, or CLI:
```powershell
.\.venv\Scripts\python.exe -m app.cli import --scope seller-27670 --file "$env:USERPROFILE\Downloads\orders analysis.zip"
.\.venv\Scripts\python.exe -m app.cli verify --scope seller-27670
```
Local data lives in returnledger.db. Keep this database private. Use `ADMIN_USER` and a long unique `ADMIN_PASSWORD` instead of demo mode for authenticated use.

## Railway
1. Create project -> Deploy from GitHub -> your myntra-returns-payments-traker repository.
2. Add PostgreSQL service; in the application service Variables set `DATABASE_URL=${{Postgres.DATABASE_URL}}` (choose the actual database service name via Railway variable reference), `ADMIN_USER=admin`, `ADMIN_PASSWORD` to a new random password >=12 chars, `CLAIM_START_DAYS=60`, `CLAIM_END_DAYS=120`. Do NOT set DEMO_MODE. No database file is shipped. Docker builds automatically; health check is `/health`.
3. Generate public HTTPS domain, open it and authenticate using Basic auth. Use one trusted internal operator; all workspaces are accessible to that admin. Do not invite unrelated sellers as users. Start with test data. Import private ZIP via dashboard. Large import may exceed proxy request timeout; each file is its own transaction, so check Import centre before retrying; hashes skip duplicates. Smaller individual files recommended.
4. Railway console: `python -m app.cli verify --scope seller-27670`. Health: `curl -fsS http://localhost:${PORT:-8080}/health` (if curl installed) or Python urllib. Do not place reports, secrets, or real DB in GitHub.

## Import formats
Original reports retained and downloadable. Header-based adapters: Ready to Ship, Seller Orders, Seller Returns, Elites Order Analysis, Elites Monthly Order Item, tax sales, SPF, settlement, statewise. CSV templates below are normalized interfaces (not official bank/POD formats). Use one seller workspace for one marketplace seller account.

```csv
UTR,Credit Amount,Credit Date,Bank Transaction ID
DEMO001,50000,2026-11-30,BANK001
```
```csv
AWB,POD Type,POD Date,POD Reference,Platform
DEMO-AWB-1,pickup,2026-11-30,POD001,myntra
```
```csv
Order ID,UTR,Net Amount,Allocation ID,Payment Date,Platform
DEMO-RELEASE,DEMO001,50000,ALLOC001,2026-11-30,myntra
```
```csv
Order ID,Cancelled Date,Order Date,Platform
DEMO-RELEASE,2026-11-30,2026-11-29,myntra
```
POD type is `pickup` or `return`. POD CSV is an operator-verified physical receipt/pickup index; store original PDF/EML/image separately in Import centre. It does not automatically extract AWB or verify email sender/signature. Bank and allocation files must contain real verified data. UTR match alone does not mark an order paid. `Order ID` in normalized allocation/cancellation refers to release ID; use correct platform. No direct marketplace API or email access in R1. Do not submit claims based on dashboard alone.

## Design / testing
See docs/ARCHITECTURE.md and docs/TESTING.md. Original datasets were analyzed privately, NOT included in this repo. Reports and DB are excluded from Git. Single admin pilot with basic auth, input and expansion limits, file hashes, export formula-escaping, parameterized DB access, evidence log, security headers. Not a penetration test or compliance audit. PostgreSQL integration and Railway deployment need real environment testing.
