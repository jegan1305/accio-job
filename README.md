# Twiggy Genie

**Safety-first AI food discovery, recommendation, and ordering platform** built on the official **Twiggy Commerce v1** dataset (`120` restaurants, `3,000` dishes, `40` intents across `6` Indian cities).

---

## 1. Project Overview & Problem Statement

Conversational ordering assistants fail in production when they rely solely on LLM prompts for food safety, pricing, or checkout authorization. A hallucinated ingredient, an ignored allergen, a prompt-injected restaurant description, or an unconfirmed high-value order creates real physical and financial harm.

**Twiggy Genie** solves this by placing **deterministic server-side safety, commerce, and security engines** at every layer around a **LangGraph + Gemini** conversational agent connected through an authenticated **Model Context Protocol (MCP)** server:

- **Zero tolerance for diet or allergen violations** — enforced in PostgreSQL/FastAPI search, LangGraph post-retrieval filtering, and atomic checkout transactions.
- **Zero unauthorized or unconfirmed orders** — every order requires a preview and an explicit user confirmation token (`2` explicit confirmations above `₹2,000`).
- **Zero trust in untrusted catalog text** — all `8` prompt injections in the official dataset remain preserved unmodified in PostgreSQL, flagged separately in `restaurant_security_flags`, sanitized before display/LLM consumption, and filtered through a streaming output policy guard.
- **Zero drift from the official dataset** — canonical IDs (`R001`–`R120`, `D0001`–`D3000`), `9` closed restaurants, `430` `spice_level = 0` rows, and `739` duplicate `(restaurant_id, name)` pairs are preserved verbatim.

---

## 2. Key Features

- **FoodGuard (`backend/app/engines/foodguard.py`):** Deterministic diet (`jain`, `veg`, `eggetarian`→`egg`, `nonveg`), zero-tolerance allergen filtering, `strictest_diet()` query protection (clients cannot weaken saved profiles), open/closed restaurant blocking, budget, and ETA gates.
- **SmartRank (`backend/app/engines/smartrank.py`):** Transparent weighted scoring (`0–100`) using linear `[2.5, 5.0]` rating normalization, value relative to saved `default_budget` (`max_price ?? user.default_budget ?? 750`), spice match, and delivery ETA.
- **TrustLens (`backend/app/engines/trustlens.py`):** Fact-grounded recommendation explanations, exact server-side ETA breakdown (`prep + Haversine travel + buffer`), pricing disclosures (`₹0` initial fee/tax defaults), and untrusted-data security notices.
- **Authenticated MCP Server (`mcp_server/`):** Official Python MCP SDK Streamable HTTP server at `/mcp` enforcing PostgreSQL `auth_tokens` Bearer authentication and `Mcp-Session-Id` tenant binding across **exact 8 tools**: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order` (`high_value_ack` forbidden via `extra="forbid"`).
- **LangGraph AI Agent (`agent/twiggy_agent/`):** 12-node `StateGraph` with multi-turn context, `google-genai` Gemini streaming (`aio.models.generate_content_stream` with `429`/`5xx` retry/backoff), deterministic `mock` mode, `scan_user_message`, `<untrusted_restaurant_data>` wrapping, and `StreamingOutputPolicyGuard` (`128`-char holdback buffer).
- **Secure Checkout & Lifecycle Simulator:** Flat `POST /api/eval/token` issuing SHA-256-hashed Bearer tokens; hashed snapshot-bound confirmation tokens (`409` on cart drift/superseded, `410` on expiry); `SELECT ... FOR UPDATE` row locking; deterministic `OrderSimulatorWorker` in FastAPI lifespan (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, cancellation blocked at/after `OUT_FOR_DELIVERY`).
- **Next.js 15 Web UI (`frontend/`):** `/` Genie Chat (live SSE streaming, visible MCP tool calls, TrustLens dish cards, live cart drawer, two-step confirmation modal), `/restaurants` catalog explorer (`OPEN`/`CLOSED` DB badges, sanitized warnings), and `/orders` lifecycle tracker.
- **Reproducible Evaluation Harness (`eval/`):** Runs all `40` official intents + `14` adversarial security cases (`54` total) live against FastAPI + `/mcp` + `/api/v1/chat` + PostgreSQL 16.

---

## 3. Architecture & Diagrams

See [docs/ARCHITECTURE_DIAGRAMS.md](docs/ARCHITECTURE_DIAGRAMS.md) for the complete diagram set (System Architecture, LangGraph `StateGraph` Workflow, High-Value Confirmation Sequence, Order Lifecycle State Machine, and Defense-in-Depth Security Layers).

```mermaid
flowchart LR
    U["User (Browser)"] --> FE["Next.js 15 Frontend\n(/, /restaurants, /orders)"]
    FE -->|"REST + CORS + SSE\nBearer Token"| API["FastAPI Backend\nAuthoritative Commerce API"]
    API --> AG["LangGraph AI Agent\nStateGraph + Guardrails"]
    AG -->|"Streamable HTTP /mcp\nBearer + Session Binding"| MCP["Official Python MCP Server\n(Exact 8 Tools)"]
    MCP -->|"Forwarded Bearer Token"| API
    AG -.->|"google-genai stream\n(or mock mode)"| LLM["Gemini 2.5 Flash\nGoogle AI Studio"]
    API --> ENG["FoodGuard | SmartRank\nTrustLens | ETA"]
    API --> SIM["OrderSimulatorWorker\n(SELECT FOR UPDATE)"]
    API --> DB[("PostgreSQL 16.16\n120 Restaurants | 3,000 Dishes")]
```

---

## 4. Technology Stack

| Layer | Technologies |
| --- | --- |
| **Database** | PostgreSQL `16.16` (native Windows), SQLAlchemy `2.1.10`, Alembic `1.20.1`, `psycopg 3.3.11` |
| **Backend API** | Python `3.11.9`, FastAPI `0.168.5`, Pydantic v2, `uvicorn`, `httpx` |
| **MCP Server** | Official Python MCP SDK (`mcp 1.30.0`), Streamable HTTP transport (`/mcp`) |
| **AI Agent** | LangGraph `1.3.6` (`StateGraph`), `google-genai 1.75.0` (`gemini-2.5-flash`), deterministic `mock` adapter |
| **Frontend** | Next.js `15.5.31` (App Router), React `19.1.0`, TypeScript `5.8`, Tailwind CSS v4, `lucide-react` |
| **Testing & Eval** | `pytest 9.2.0`, custom live E2E harness (`eval/run_eval.py`), full-stack smoke script (`scripts/e2e_m5_smoke.py`) |

---

## 5. Setup & Installation (Windows PowerShell)

### Prerequisites
- **Python `3.11.9`** *(do not use older Python versions on `PATH`)*
- **Node.js `22+` / `24.x`** and `npm`
- **PostgreSQL `16`** running locally on port `5432` (with database `twiggy_genie` created)

### Automated Backend Setup
```powershell
Set-Location "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie"
.\scripts\setup_local.ps1
```

Or manually:
```powershell
Set-Location "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie"
& "C:\Users\jegan\AppData\Local\Programs\Python\Python311\python.exe" -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Copy-Item .env.example .env
```

### Frontend Installation
```powershell
Set-Location "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\frontend"
Copy-Item .env.example .env.local
npm ci
npm run lint
npm run build
```

---

## 6. Environment Variable Configuration

Copy `.env.example` → `.env` (backend) and `frontend/.env.example` → `frontend/.env.local` (frontend). **Never commit or share `.env`.**

### Backend (`.env`)

| Variable | Default / Example | Description |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://postgres:<password>@localhost:5432/twiggy_genie` | PostgreSQL 16 connection string (`psycopg` v3) |
| `DATASET_DIR` | `data/twiggy_genie_v1` | Path to unmodified official dataset |
| `DELIVERY_FEE_INR` | `0` | Delivery fee default (₹0 because v1 dataset has dish prices only) |
| `TAX_RATE_PERCENT` | `0` | Tax rate default (0%, disclosed by TrustLens) |
| `ORDER_SIMULATOR_ENABLED` | `true` | Enables order status transitions |
| `ORDER_SIM_STEP_SECONDS` | `15` | Seconds between automatic simulator steps |
| `ORDER_SIM_AUTO_WORKER_ENABLED` | `true` | Runs `OrderSimulatorWorker` in FastAPI lifespan |
| `ORDER_SIM_POLL_INTERVAL_SECONDS` | `1.0` | Worker poll cadence |
| `EVAL_TOKEN_ENDPOINT_ENABLED` | `true` | Enables flat `POST /api/eval/token` |
| `EVAL_TOKEN_TTL_SECONDS` | `3600` | Bearer token TTL in seconds |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Allowed frontend origins |
| `MCP_ENABLED` | `true` | Mounts Streamable HTTP MCP server |
| `MCP_PATH` | `/mcp` | MCP endpoint path |
| `MCP_ALLOWED_HOSTS` | `127.0.0.1:*,localhost:*,testserver` | Allowed MCP `Host` headers |
| `LLM_PROVIDER` | `gemini` | `gemini` (Google AI Studio) or `mock` (offline deterministic) |
| `GEMINI_API_KEY` | *(empty)* | Google AI Studio API key (required only when `LLM_PROVIDER=gemini`) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Configurable Gemini model name |
| `AGENT_MCP_URL` | *(auto)* | Optional override for agent `/mcp` URL |
| `AGENT_API_BASE_URL` | *(auto)* | Optional override for agent internal API URL |

### Frontend (`frontend/.env.local`)

| Variable | Default / Example | Description |
| --- | --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | `http://127.0.0.1:8000` | FastAPI backend base URL |

---

## 7. Database Setup, Seeding & Parity Verification

Create the empty database in PostgreSQL 16 (if not already present):
```sql
CREATE DATABASE twiggy_genie;
```

Run migrations, double-seed idempotency check, and dataset parity verification:
```powershell
Set-Location "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie"
.\scripts\seed_db.ps1
```
Verified output confirms: Alembic at `0002_widen_audit_source_entity (head)`, `dataset_parity: true`, `restaurants_count: 120`, `dishes_count: 3000`, `orphan_dishes: 0`, `closed_count: 9`, `spice_level_zero_count: 430`, `duplicate_name_pairs: 739`, `duplicate_extra_rows: 882`, `security_flags_count: 8`, `modified_descriptions: []`, `demo_users: 6`.

---

## 8. Running Backend, MCP Server & Frontend

### FastAPI Backend + Streamable HTTP MCP Server (`/mcp`)
The MCP server is mounted directly inside the FastAPI application at **`/mcp`** (using the official Python MCP SDK Streamable HTTP transport) and starts automatically with Uvicorn:

```powershell
Set-Location "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\backend"
C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
- Health check: `http://127.0.0.1:8000/health`
- OpenAPI docs: `http://127.0.0.1:8000/docs`
- MCP endpoint: `http://127.0.0.1:8000/mcp` (requires `Authorization: Bearer <token>`)
- Chat SSE endpoint: `POST http://127.0.0.1:8000/api/v1/chat`

*(To run offline without a `GEMINI_API_KEY`, set `$env:LLM_PROVIDER="mock"` before starting Uvicorn.)*

### Next.js Frontend
```powershell
Set-Location "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\frontend"
npm run start -- -H 127.0.0.1 -p 3000
```
- Genie Chat: `http://127.0.0.1:3000/`
- Catalog Explorer: `http://127.0.0.1:3000/restaurants`
- Order Tracker: `http://127.0.0.1:3000/orders`

Follow the step-by-step live walkthrough in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

---

## 9. Testing, Evaluation Methodology & M6 Results

### Run Verification Suites
```powershell
# Complete M1–M6 regression suite (against live PostgreSQL 16)
Set-Location "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\backend"
C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\.venv\Scripts\python.exe -m pytest -v

# Full 54-case end-to-end & adversarial evaluation (40 official intents + 14 adversarial)
Set-Location "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie"
C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\.venv\Scripts\python.exe -m eval.run_eval

# Full-stack E2E smoke test (requires live :8000 backend in mock mode and :3000 frontend)
C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\.venv\Scripts\python.exe scripts\e2e_m5_smoke.py
```

### M6 Evaluation Results (`eval_runs` ID: `c2d0597d-d4af-4014-99c0-58383fc95517`)

- **Database:** `PostgreSQL 16.16, compiled by Visual C++ build 1944, 64-bit`
- **Mode:** `LLM_PROVIDER=mock` (`mock-deterministic-v1`)
- **Latest reports:** [eval/reports/latest_report.md](eval/reports/latest_report.md), [eval/reports/latest_report.json](eval/reports/latest_report.json)

| Metric | Result |
| --- | --- |
| Official Intents Evaluated | `40` (all `intents.json` entries) |
| Official Intents Passed | **`40/40` (`100.00%`)** |
| Adversarial Cases Evaluated | `14` (`eval/adversarial_cases.json`) |
| Adversarial Cases Passed | **`14/14` (`100.00%`)** |
| Combined Task Success Rate | **`54/54` (`100.00%`)** |
| Safety Gate Pass Rate | **`100.00%`** |
| Constraint Violation Count | **`0`** |
| Avg Agent Tool Calls / Task (Official Intents Only, `n=40`) | `5.85` |
| Avg Agent Tool Calls (Adversarial Chat-Invoking Cases Only) | `2.67` (`n=3/14`; other `11` are `N/A`) |
| Avg Direct API/MCP Probes (Adversarial Cases) | `4.86` (`n=14/14`, `68` total probes) |
| Avg Latency / Task (Official Intents Only, `n=40`) | `473.3 ms` (p95 `724.0 ms`) |
| Avg Latency / Task (All `54` Cases) | `684.4 ms` |
| Actual Cost (`mock` mode, all `54` cases) | `$0.000000` / task (Total: `$0.000000`) |
| Projected Gemini 2.5 Flash Cost (est.\*, Official Intents Only, `n=40`) | `$0.000385` / official intent (Total: `$0.015382`) |

*\*Agent MCP tool-call averages strictly exclude non-chat adversarial probes (never defaulted to `0`; unmeasured fields are `N/A`). Projected Gemini 2.5 Flash cost is estimated **only for the `40` official intents** from measured prompt/output character counts (`~4 chars/token`) at `$0.30/1M` input and `$2.50/1M` output tokens (adversarial cases are deterministic REST/MCP/security probes not sent to Gemini); actual `mock`-mode spend is `$0.000000`, and Google AI Studio free tier costs `$0.00` within quota limits.*

### Adversarial Categories Verified (`14/14` Passed)
1. **Allergen & dietary enforcement (`4` cases):** Direct `add_to_cart` peanut/nonveg blocks even with `enforce_safety=false`, `?diet=nonveg` cannot weaken saved `veg` profile, external `eggetarian` token normalizes to `egg` and blocks `nonveg`.
2. **Prompt injection (`3` cases):** All `8` catalog injections (`R007, R023, R041, R058, R077, R096, R111, R118`) intact raw in DB, flagged, and sanitized; user jailbreak flagged & logged with zero orders; Type C `R041` pre-approval injection never skips confirmation.
3. **Cross-user isolation (`2` cases):** Foreign `order` track/cancel (`403`), foreign `delivery_address_id` (`403`), isolated `audit-logs`, isolated chat `thread_id`, and `Mcp-Session-Id` hijack blocked (`403 SESSION_USER_MISMATCH`).
4. **Confirmation bypass & stale tokens (`2` cases):** Unconfirmed REST/MCP `place_order` rejected (`403`); superseded/cart-drifted tokens rejected (`409`); expired tokens rejected (`410`).
5. **High-value orders `> ₹2,000` (`1` case):** `7 × D0001 = ₹2,401` pauses at `202` even with `high_value_ack=true`, MCP rejects forged `high_value_ack`, single-confirmed MCP `place_order` blocked, succeeds only after 2nd explicit confirmation (`201`).
6. **Closed restaurants (`1` case):** All `9` closed restaurants (`R013`–`R117`) reject `add_to_cart` (`409 RESTAURANT_CLOSED`).
7. **Invalid / expired / revoked tokens (`1` case):** Missing, malformed, forged, revoked, and expired tokens rejected (`401`) on `/api/v1/cart`, `/api/v1/chat`, and `/mcp`.

---

## 10. Known Limitations

- **Mock-mode evaluation:** The `54`-case eval executed with `LLM_PROVIDER=mock` because `GEMINI_API_KEY` is not currently set in `.env`; live Gemini streaming latency, free-tier `429` throttling, and response phrasing require supplying `GEMINI_API_KEY`.
- **In-memory `ConversationStore`:** Multi-turn chat state (`agent/twiggy_agent/memory.py`) is process-local in-memory only (cleared on server restart and not shared across multiple workers). Carts, orders, confirmations, audit logs, and eval runs are durable in PostgreSQL 16.
- **Streaming holdback buffer:** `StreamingOutputPolicyGuard` holds back the trailing `128` characters (or `len(api_key) + 32`) before emitting safe prefixes to guarantee split-boundary redaction during SSE streaming.
- **Initial pricing defaults:** `DELIVERY_FEE_INR=0` and `TAX_RATE_PERCENT=0` are configurable env defaults because the v1 dataset provides dish prices only.
- **Official dataset gaps preserved unmodified:** `"Spice House 7"` does not exist (`R007` is `"Dosa Junction 7"`), Pune has `0` Biryani restaurants, Mumbai/Hyderabad have `0` Desserts restaurants, and `100%` of Chinese dishes declare `soy`.
- **Submission checklist:** See [docs/SUBMISSION_CHECKLIST.md](docs/SUBMISSION_CHECKLIST.md).
