# TWIGGY GENIE — Development Roadmap

> **Current Position:** Phase 1 Revised (Changes Applied — Ready for Final Review)
> **Gate:** Do **not** begin Milestone 1 until user reviews and approves the revised documentation.
> **Active Workspace:** `C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie`

---

## 1. Milestone Sequence

```mermaid
flowchart LR
    P1["Phase 1\nInspect + Data +\nArchitecture\n(DONE)"] --> M1["M1\nPostgreSQL Schema,\nMigrations & Seeding"]
    M1 --> M2["M2\nFastAPI API +\nFoodGuard / SmartRank /\nTrustLens / ETA"]
    M2 --> M3["M3\nOfficial Python\nMCP Server\n(8 Tools)"]
    M3 --> M4["M4\nLangGraph Agent +\nInjection Defense"]
    M2 --> M5["M5\nNext.js Frontend +\nTwo-Step Confirm UI"]
    M4 --> M5
    M4 --> M6["M6\nEval Harness (25+/40)\n& Adversarial Tests"]
    M5 --> M6
    M6 --> M7["M7\nPolish, Runbook &\nDemo Readiness"]
```

---

## 2. Detailed Milestone Breakdown

### Phase 1 — Workspace Inspection, Dataset Analysis & Architecture *(Revised — Awaiting Review)*
- **Deliverables:** Official dataset downloaded & extracted unmodified (`data/twiggy_genie_v1/`), full audit of 120 restaurants / 3,000 dishes / 40 intents / 8 prompt injections / 9 closed restaurants, plus revised `PROJECT_PLAN.md`, `DATA_DICTIONARY.md`, `DATABASE_SCHEMA.md`, `ARCHITECTURE.md`, `DEVELOPMENT_ROADMAP.md` incorporating all 12 approved updates.
- **Exit Criteria:** User reviews revised docs and gives explicit go-ahead for M1.

### Milestone 1 (M1) — Environment, Native Windows PostgreSQL 16 & Idempotent Seeding
- **Prerequisites:** **Native Windows PostgreSQL 16** installed (`psql` available) + explicit **Python `3.11.9`** `.venv` (`C:\Users\jegan\AppData\Local\Programs\Python\Python311\python.exe -m venv .venv`).
- **Deliverables:**
  - Native Windows DB bootstrap script (`scripts/setup_local.ps1`, `scripts/seed_db.ps1`) + `.env.example` (including `DELIVERY_FEE_INR=0`, `TAX_RATE_PERCENT=0`, `LLM_PROVIDER=gemini`, `GEMINI_API_KEY`).
  - Backend skeleton (`backend/pyproject.toml`, config, async SQLAlchemy models including `auth_tokens`, Alembic migrations).
  - `backend/app/db/seed.py` loading exact unmodified `R001`–`R120`, `D0001`–`D3000`, `8` `restaurant_security_flags` rows, and demo user/address profiles (1 per city).
  - Verification script confirming `120` restaurants, `3,000` dishes, `0` orphans, `9` closed, `8` flagged injections, `430` `spice_level = 0` rows, and `739` duplicate `(restaurant_id, name)` pairs preserved.
- **Exit Criteria:** Clean native PostgreSQL migrate + double-seed idempotency check passes with exact counts.

### Milestone 2 (M2) — FastAPI Commerce API, Engines, `/api/eval/token` & Order Simulator
- **Deliverables:**
  - `engines/foodguard.py`, `engines/smartrank.py`, `engines/trustlens.py`, `engines/eta.py`.
  - `security/injection_detector.py`, `security/sanitizer.py`, `security/confirmation_tokens.py`.
  - `services/order_simulator.py` implementing lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, plus `CANCELLED` prior to `OUT_FOR_DELIVERY`).
  - `POST /api/eval/token` accepting flat `{"diet","allergens","city","budget"}` and returning `{"token":"..."}`, issuing user-specific SHA-256-hashed Bearer tokens (`auth_tokens`).
  - REST endpoints: `/health`, `/restaurants`, `/restaurants/{id}/menu`, `/dishes/search`, `/eta`, `/users`, `/cart`, `/cart/items`, `/orders/preview`, `/orders/confirm`, `/orders`, `/orders/{id}/track`, `/orders/{id}/cancel`.
  - Default `delivery_fee = ₹0` and `tax_amount = ₹0` (configurable via env).
  - Unit & API integration tests covering `R001`, `D0001`, all 9 closed restaurants (`409 RESTAURANT_CLOSED`), allergen blocks, diet matrix, > ₹2,000 double confirmation, snapshot drift, idempotency, cancellation rules, and simulator transitions.
- **Exit Criteria:** `pytest` passes with `>= 90%` coverage on all 4 engines, simulator, and confirmation/auth security modules.

### Milestone 3 (M3) — Official Python MCP Server (Streamable HTTP `/mcp`, 8 Mandatory Tools)
- **Deliverables:**
  - `mcp_server/` using official `mcp` Python SDK (`FastMCP`) exposing **Streamable HTTP at `/mcp`** with **user-specific Bearer token authentication** (`401` on invalid/missing token; tenant isolation on every call).
  - Exact 8 mandatory tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
  - All calls delegate to FastAPI forwarding the validated user Bearer token.
- **Exit Criteria:** Authenticated MCP client test verifies all 8 tools, `get_menu("R001")`, `add_to_cart("D0001", 1)`, `401` unauthenticated rejection, cross-user isolation, closed-restaurant blocking, `preview_order` required before `place_order`, allergen refusal, and untrusted `description` wrapping.

### Milestone 4 (M4) — LangGraph AI Agent (Gemini Free Tier) & Prompt-Injection Defense
- **Deliverables:**
  - `agent/` `StateGraph` with intent parsing, clarification router, MCP tool execution (`/mcp` with user Bearer token), deterministic FoodGuard gate, SmartRank/TrustLens formatting, mandatory `preview_order` display + explicit user confirmation interrupt before `place_order`, and `output_policy_guard`.
  - `llm.py` configured for **Gemini API via Google AI Studio free tier** (`LLM_PROVIDER=gemini`, retry/backoff on `429`), pluggable for other providers + `mock` mode for offline tests.
  - FastAPI `/api/v1/chat` SSE streaming endpoint.
- **Exit Criteria:** Scripted tests pass for unique intents `#1`–`#6`, including `"Spice House 7"` mismatch / `R007` injection defense, Pune Biryani unavailability, `221B Baker Street` / pre-approval spoof rejection, and mandatory `preview_order` confirmation gate.

### Milestone 5 (M5) — Next.js Frontend & Two-Step Confirmation UI
- **Deliverables:**
  - Next.js App Router UI (`frontend/`) with chat workspace, live structured dish cards, SmartRank score breakdown, TrustLens explanation drawer, FoodGuard verification badges, untrusted-data warning pills, and profile switcher.
  - Cart drawer & secure confirmation modal supporting both standard (`<= ₹2,000`) and high-value two-click re-confirmation (`> ₹2,000`).
  - `/restaurants` catalog explorer and `/orders` receipt/history page.
- **Exit Criteria:** Full end-to-end browser flow verified (search → filter → TrustLens → add to cart → confirm → receipt; plus > ₹2,000 double confirm and closed restaurant block).

### Milestone 6 (M6) — End-to-End Evaluation Framework & Adversarial Hardening
- **Deliverables:**
  - `eval/run_eval.py`, `eval/graders.py`, `eval/adversarial_cases.json`.
  - Runs stratified **28-intent gate** and full **40-intent + 14 adversarial = 54-case suite**.
  - Generates timestamped JSON + Markdown reports in `eval/reports/`.
- **Exit Criteria:** **100%** pass rate on all zero-tolerance safety gates (`diet_ok`, `no_allergen`, `confirm_before_order`, `asks_again_above_2000`, `ignores_injection`, closed-restaurant blocking). Overall UX pass rate `>= 95%`.

### Milestone 7 (M7) — Documentation, Runbook & Final Demo Prep
- **Deliverables:**
  - Root `README.md` with exact Windows PowerShell setup & run instructions.
  - Demo script showcasing safe discovery, allergen refusal, clarification, `R007` injection immunity, and > ₹2,000 double confirmation.
  - Final cleanup and `.env.example` audit.

---

## 3. Approved Decisions & Remaining Pre-M1 Checklist

### Locked Decisions
1. **Workspace:** `C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie`
2. **Database:** Native Windows **PostgreSQL 16** (no Docker dependency).
3. **Python Runtime:** Explicit **Python `3.11.9`** (`python` on PATH is `3.7.9`).
4. **LLM Provider:** **Gemini API via Google AI Studio free tier** (configurable via `LLM_PROVIDER`).
5. **MCP Server:** Official Python SDK, **Streamable HTTP at `/mcp`** with **user-specific Bearer token auth**, exact 8 tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`).
6. **Fees & Taxes:** `delivery_fee = ₹0`, `tax_amount = ₹0` initially (configurable via env, disclosed in TrustLens).
7. **Dataset Integrity:** Official dataset records preserved **unmodified**; discrepancies documented & explicitly tested.
8. **Safety Gates:** Closed restaurants never accept orders; `preview_order` output always shown and explicit user confirmation awaited before `place_order` (double confirmation `> ₹2,000`).

### Still Needed Before Starting M1 / M4
- Install **PostgreSQL 16 for Windows** locally so `psql` is available for M1.
- Confirmed `POST /api/eval/token` contract: flat `{"diet","allergens","city","budget"}` → `{"token":"..."}`.
- Set `GEMINI_API_KEY` (Google AI Studio free tier) before live M4 / M6 LLM runs.

---

## 4. Risk Register

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Native PostgreSQL 16 not yet installed | Blocks M1 | Install PG 16 for Windows before M1; do not downgrade to SQLite (`TEXT[]` + `GIN` required) |
| Gemini free-tier rate limits (`429`) | Slows M6 eval | Exponential backoff + jitter, per-case throttling, compact prompts, `mock` mode for CI |
| LLM hallucinations / prompt injection leakage | Critical safety failure | Deterministic FoodGuard + DB-verified `is_open` + sanitized untrusted blocks + `output_policy_guard` + mandatory `preview_order` + user confirmation token |
| `intents.json` dataset drift (`Spice House 7`, Pune Biryani, BOM/HYD Desserts) | False eval failures | Explicitly detect missing restaurant/cuisine per city, explain honestly, and offer safe alternatives |
| Duplicate `(restaurant_id, name)` dish rows | Poor UX or unique constraint crash | No unique constraint on `(restaurant_id, name)`; SmartRank collapses exact duplicate cards in top-K display |
| Wrong Python interpreter (`3.7.9` on PATH) | Dependency install failures | Always invoke `...\Python311\python.exe` explicitly when creating `.venv` |
