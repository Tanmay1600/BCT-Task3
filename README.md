# AI-Powered WhatsApp Marketing Analytics Bot

A production-minded FastAPI backend that accepts natural-language marketing and advertising spend questions over WhatsApp (via the official Meta WhatsApp Cloud API), translates them into validated read-only PostgreSQL `SELECT` queries using the Groq LLM API, executes them against `marketing_analytics`, and returns concise, human-readable answers.

---

## Features

- **Natural Language to SQL (Groq API):** Converts flexible natural-language questions into parameterized PostgreSQL queries using structured JSON output.
- **Strict SQL Security:** AST-level validation via SQLGlot (`SELECT`-only, table allowlist, forbidden function blocking, multi-statement rejection, parameter binding, `LIMIT` capping, and PostgreSQL `READ ONLY` transactions with statement timeouts).
- **Accurate Marketing KPIs:** Computes aggregate `Total Spend`, `Impressions`, `Clicks`, `Conversions`, `CPC`, `CPA`, `CTR`, `Conversion Rate`, and `ROAS` with safe zero-denominator handling.
- **Timezone & Date Intelligence:** Defaults to `Asia/Kolkata` and distinguishes calendar weeks (`this week`, `last week`) from rolling windows (`last 7 days`, `last 30 days`), asking for clarification on ambiguous month-only queries (e.g., `"July"` without a year).
- **Official Meta WhatsApp Cloud API Integration:** Supports `GET /webhook` verification, `POST /webhook` event ingestion with `X-Hub-Signature-256` validation, message deduplication, status-update filtering, and unsupported-message handling.
- **Deterministic Synthetic Dataset:** Reproducible seeder generating 65 days of multi-platform, multi-ad-set campaign data including active, paused, completed, and zero-conversion campaigns.

---

## Architecture

```text
WhatsApp User ──▶ Meta Cloud API ──▶ POST /webhook (FastAPI)
                                           │
Local Tester  ─────────────────────▶ POST /api/query
                                           │
                                           ▼
                                  AnalyticsService
                                  ├── NLToSQLService (Groq Structured JSON)
                                  ├── SQLValidator (SQLGlot AST + Allowlist)
                                  ├── SafeQueryExecutor (Read-Only PostgreSQL)
                                  └── ResponseFormatter (WhatsApp-friendly text)
```

---

## Technology Stack

- **Backend:** Python 3.12+, FastAPI, Uvicorn, Pydantic v2, Pydantic Settings
- **Database:** PostgreSQL (`marketing_analytics`), SQLAlchemy 2.0, `psycopg2-binary`, Alembic
- **AI / NL-to-SQL:** Groq Python SDK (`groq`)
- **SQL Safety:** SQLGlot (`sqlglot`)
- **WhatsApp Integration:** Official Meta WhatsApp Cloud API via `httpx`
- **Testing:** Pytest, FastAPI `TestClient`, `httpx.MockTransport`

---

## Project Structure

```text
c:\BCT\
├── app/
│   ├── main.py
│   ├── api/routes/
│   │   ├── health.py
│   │   ├── query.py
│   │   └── webhook.py
│   ├── core/
│   │   ├── config.py
│   │   ├── logging.py
│   │   └── security.py
│   ├── database/
│   │   ├── connection.py
│   │   ├── models.py
│   │   ├── seed.py
│   │   └── migrations/
│   ├── schemas/
│   │   ├── analytics.py
│   │   ├── query.py
│   │   └── whatsapp.py
│   ├── services/
│   │   ├── analytics_service.py
│   │   ├── groq_service.py
│   │   ├── nl_to_sql.py
│   │   ├── query_executor.py
│   │   ├── response_formatter.py
│   │   ├── sql_validator.py
│   │   └── whatsapp_service.py
│   └── utils/
│       ├── date_parser.py
│       └── metric_calculator.py
├── tests/
│   ├── conftest.py
│   ├── test_analytics.py
│   ├── test_database.py
│   ├── test_health.py
│   ├── test_nl_to_sql.py
│   ├── test_sql_validator.py
│   ├── test_webhook.py
│   └── test_whatsapp.py
├── alembic.ini
├── pyproject.toml
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

---

## Prerequisites

- Python 3.12+
- PostgreSQL 15+ (with `marketing_analytics` database created in pgAdmin)
- Groq API key ([console.groq.com](https://console.groq.com))
- Meta Developer App with WhatsApp Cloud API enabled
- `ngrok` (for exposing local FastAPI to Meta webhooks)

---

## Setup & Installation

### 1. Install Dependencies

```powershell
python -m pip install -r requirements.txt
```

### 2. PostgreSQL Database Setup (pgAdmin)

1. Open **pgAdmin** and connect to your local PostgreSQL server (`localhost:5432`).
2. Ensure a database named **`marketing_analytics`** exists (Right-click **Databases → Create → Database...**).
3. *(Recommended for production)* Create a read-only PostgreSQL role for query execution or ensure your app user has standard privileges (the app also enforces `SET TRANSACTION READ ONLY` and `statement_timeout` on every analytics query).

### 3. Environment Variable Configuration

Your existing `.env` already contains your Meta WhatsApp credentials (`APP_ID`, `APP_SECRET`, `PHONE_NUMBER_ID`, `ACCESS_TOKEN`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `VERIFY_TOKEN`, `TEST_NUMBER`).

Add the missing required variables to `.env` (see `.env.example` for reference):

```env
# Missing variables to add to .env:
DATABASE_URL=postgresql+psycopg2://postgres:<YOUR_POSTGRES_PASSWORD>@localhost:5432/marketing_analytics
GROQ_API_KEY=<YOUR_GROQ_API_KEY>
GROQ_MODEL=openai/gpt-oss-20b

# Optional defaults:
APP_ENV=development
APP_TIMEZONE=Asia/Kolkata
CURRENCY=INR
META_API_VERSION=v21.0
```

> **Security Note:** Never commit `.env` to Git. All API keys and tokens are redacted from application logs.

### 4. Run Database Migrations

```powershell
alembic upgrade head
```

This creates the 4 normalized tables: `platforms`, `campaigns`, `ad_sets`, and `daily_spends`.

### 5. Seed Synthetic Marketing Data

```powershell
python -m app.database.seed --seed 42 --days 65
```

- Generates 65 days of deterministic data ending on today's date (`Asia/Kolkata`).
- Populates 4 platforms (`Meta`, `Google`, `LinkedIn`, `YouTube`), 10 campaigns (active, paused, completed, plus 2 zero-conversion campaigns), 20 ad sets, and daily spend records.
- Safe to rerun: existing records are preserved without duplication.

---

## Running & Testing Locally (Without Public Webhook)

### Start FastAPI Server

```powershell
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### Verify Health Endpoint

```powershell
curl http://localhost:8000/health
```

### Test Natural-Language Analytics via `POST /api/query`

```powershell
curl -X POST http://localhost:8000/api/query `
  -H "Content-Type: application/json" `
  -d '{"question": "What is today'\''s total spend?"}'
```

### Run Automated Test Suite

Tests run fully offline using an in-memory SQLite database and mocked Groq/Meta clients:

```powershell
pytest -v
```

---

## External Integration: Groq & Meta WhatsApp Cloud API

### Configuring Groq

1. Create an API key in the [Groq Console](https://console.groq.com/keys).
2. Set `GROQ_API_KEY` and optionally `GROQ_MODEL` (default: `openai/gpt-oss-20b`) in `.env`.

### Exposing Local Server with `ngrok`

1. Start FastAPI on port `8000`.
2. Start an `ngrok` tunnel:

```powershell
ngrok http 8000
```

3. Copy the HTTPS forwarding URL (e.g., `https://<random-id>.ngrok-free.app`).

### Configuring Meta Webhook Subscription

1. Go to **Meta for Developers → Your App → WhatsApp → Configuration**.
2. Under **Webhook**, click **Edit**:
   - **Callback URL:** `https://<random-id>.ngrok-free.app/webhook`
   - **Verify Token:** The exact `VERIFY_TOKEN` value from your `.env`.
3. Click **Verify and Save** (`GET /webhook` will validate `hub.mode`, `hub.verify_token`, and return `hub.challenge`).
4. Under **Webhook fields**, click **Manage** and subscribe to **`messages`**.
5. Send a WhatsApp message from your test number to your WhatsApp Business number.

---

## Locally Testable vs. Manual External Steps

| Feature | Locally Testable Now? | Notes |
|---|---|---|
| Schema, Migrations & Seeding | Yes | Requires `DATABASE_URL` in `.env` |
| SQLGlot Security Validator | Yes | Tested via `pytest` |
| `POST /api/query` | Yes | Requires `DATABASE_URL` + `GROQ_API_KEY` |
| `GET /health` | Yes | Works immediately |
| `GET /webhook` & `POST /webhook` | Unit-tested locally; live Meta delivery requires `ngrok` + Meta Dashboard setup | Complete webhook steps above after starting `ngrok` |

---

## Example WhatsApp Questions & Responses

**1. Today's Spend**
> **User:** `What is today's total spend?`
> ```text
> Marketing Spend Report
> Period: Today
>
> Total Spend: ₹26,450.25
> Active Campaigns: 7
> Total Clicks: 3,840
> Conversions: 198
> ```

**2. Top Campaigns**
> **User:** `Show me the top 3 campaigns by conversions yesterday.`
> ```text
> Top 3 Campaigns by Conversions
> Period: Yesterday
>
> 1. Summer Sale — 145 conversions
> 2. Lead Generation — 112 conversions
> 3. Festive Mega Offer — 94 conversions
> ```

**3. Platform Comparison**
> **User:** `Compare spend between Meta and Google for the last 7 days.`
> ```text
> Platform Spend Comparison
> Period: Last 7 Days
>
> Meta: ₹78,420.00
> Google: ₹69,150.00
>
> Total: ₹147,570.00
> Meta spent ₹9,270.00 more than Google.
> ```

**4. Ambiguous Date Clarification**
> **User:** `How much did we spend on Summer Sale in July?`
> ```text
> Which year did you mean for July? For example, July 2025 or July 2026.
> ```

---

## Troubleshooting

- **`DATABASE_URL is not configured`:** Add `DATABASE_URL=postgresql+psycopg2://postgres:<password>@localhost:5432/marketing_analytics` to `.env`.
- **`GROQ_API_KEY is not configured`:** Add your Groq API key to `.env`.
- **Meta Webhook Verification Fails (403):** Confirm `VERIFY_TOKEN` in `.env` matches the Verify Token entered in the Meta App Dashboard.
- **Meta Token Expired (HTTP 401):** Temporary Meta Graph API tokens expire after 24 hours; generate a permanent System User token in Meta Business Settings and update `ACCESS_TOKEN` in `.env`.
- **`ngrok` Tunnel URL Changed:** Free `ngrok` URLs change on restart; update the Callback URL in Meta Developer Dashboard whenever `ngrok` restarts.

---

## Security Considerations

- **No Direct LLM DB Access:** Groq only sees schema metadata and generates JSON; it never connects to PostgreSQL.
- **AST-Level SQL Validation:** Only single `SELECT` queries referencing allowlisted tables (`platforms`, `campaigns`, `ad_sets`, `daily_spends`) are permitted.
- **Read-Only Execution & Timeouts:** PostgreSQL sessions run with `SET TRANSACTION READ ONLY` and `statement_timeout`.
- **Webhook Signature Verification:** `POST /webhook` verifies `X-Hub-Signature-256` against `APP_SECRET` when provided.
- **Secret Redaction:** Log filters mask Meta tokens, Groq keys, and database passwords.


---

## Live Meta Marketing API & Data Source Switching

### Dual Data-Source Architecture

Both datasets coexist safely in PostgreSQL (`marketing_analytics`) using `data_source` isolation (`SYNTHETIC` vs `LIVE_META`):

```text
SYNTHETIC DATA GENERATOR ─┐
                          ├── PostgreSQL (data_source = 'SYNTHETIC' | 'LIVE_META')
META MARKETING API ───────┘
                               │
                        DataSourceService
                               │
                        Groq NL-to-SQL Engine
                               │
                        SQLGlot Validator & Read-Only Executor
                               │
                        WhatsApp Cloud API
```

- **Synthetic Data Preservation:** Existing synthetic records (`10` campaigns, `20` ad sets, `1,110` daily spend rows) are never deleted or overwritten during migrations or live Meta syncs.
- **No Cross-Source Mixing:** Queries are strictly constrained to the active `data_source` at both the Groq prompt level and the SQLGlot AST validator level.
- **No Silent Fallback:** If `ACTIVE_DATA_SOURCE=LIVE_META` is selected before a successful sync exists, the bot returns a clear error and never falls back to synthetic data.

### WhatsApp vs. Meta Marketing API Credentials

| Integration | Purpose | Environment Variables |
|---|---|---|
| **Meta WhatsApp Cloud API** | Receiving & replying to WhatsApp messages | `ACCESS_TOKEN`, `PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `VERIFY_TOKEN`, `APP_ID`, `APP_SECRET` |
| **Meta Marketing API** | Fetching ad account, campaigns, ad sets, and daily insights | `META_ADS_ACCESS_TOKEN`, `META_AD_ACCOUNT_ID`, `META_API_VERSION` |

### Additional Environment Variables

```env
ACTIVE_DATA_SOURCE=SYNTHETIC
META_ADS_ACCESS_TOKEN=<EXAMINER_MARKETING_API_TOKEN>
META_AD_ACCOUNT_ID=act_<EXAMINER_AD_ACCOUNT_ID>
META_SYNC_LOOKBACK_DAYS=60
META_SYNC_REFRESH_DAYS=7
META_SYNC_INTERVAL_MINUTES=5
ADMIN_API_KEY=<OPTIONAL_ADMIN_KEY>
```

### Synchronization & Source Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/sync/meta` | Run `initial` (60d) or `incremental` (7d) live Meta sync (protected by `X-Admin-Key` if `ADMIN_API_KEY` is set) |
| `GET` | `/api/sync/meta/status` | Latest `SyncRun` status and synced counts |
| `GET` | `/api/meta/account` | Synchronized Meta ad account metadata (`currency`, `timezone_name`, `account_status`) |
| `GET` | `/api/meta/campaigns` | Synchronized `LIVE_META` campaigns |
| `GET` | `/api/meta/ad-sets` | Synchronized `LIVE_META` ad sets |
| `GET` | `/api/data-source` | Active data source and per-source record counts (`SYNTHETIC` vs `LIVE_META`) |
| `POST` | `/api/data-source` | Switch between `SYNTHETIC` and `LIVE_META` (requires successful live sync for `LIVE_META`; never deletes records) |

### Switching Sources & Verifying Live Data

```powershell
# 1. Trigger initial live Meta sync
curl -X POST http://localhost:8000/api/sync/meta `
  -H "Content-Type: application/json" `
  -d '{"mode": "initial"}'

# 2. Switch active source to LIVE_META
curl -X POST http://localhost:8000/api/data-source `
  -H "Content-Type: application/json" `
  -d '{"data_source": "LIVE_META"}'

# 3. Query live data via Groq
curl -X POST http://localhost:8000/api/query `
  -H "Content-Type: application/json" `
  -d '{"question": "What is our total spend for the last 30 days?"}'

# 4. Switch back to SYNTHETIC anytime without losing live data
curl -X POST http://localhost:8000/api/data-source `
  -H "Content-Type: application/json" `
  -d '{"data_source": "SYNTHETIC"}'
```
