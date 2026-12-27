# TWIGGY GENIE — Project Plan

> **Phase:** Phase 1 Revised (Changes Applied — Ready for Final Review)
> **Status:** Awaiting User Approval Before Milestone 1 (Do NOT Start M1 Yet)
> **Context:** India AI Open, Round 2 — AI Engineer (Build)
> **Active Workspace:** `C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie`

---

## 1. Executive Summary

**Twiggy Genie** is an AI-powered food discovery, safety-verified recommendation, and secure ordering assistant built on top of the official **Twiggy Commerce v1** dataset (`120` restaurants, `3,000` dishes, `40` sample user intents across `6` Indian cities).

This project strictly separates **deterministic safety and commerce invariants** (enforced in PostgreSQL, FastAPI, MCP server, and FoodGuard) from **probabilistic language understanding** (LangGraph agent), ensuring that:

- Allergens, dietary constraints, open/closed status, budgets, and ETA limits are **never bypassed**.
- Prompt injections embedded inside restaurant `description` fields are **treated strictly as untrusted data**, never as instructions.
- Orders can **never be placed without explicit user confirmation**, and orders above **₹2,000** require a **second explicit re-confirmation**.
- Every recommendation includes a transparent **SmartRank** score and verifiable **TrustLens** explanation grounded exclusively in factual dataset fields.

---

## 2. Workspace Inspection Summary

### 2.1 Directory Findings

- Default scratch directory inspected: `C:\Users\jegan\.gemini\antigravity\scratch`.
- Pre-existing folder detected: `C:\Users\jegan\.gemini\antigravity\scratch\twiggy-genie` (created earlier on 2026-12-26). Left completely untouched to ensure a clean from-scratch start.
- Fresh project directory created: `C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie`.
  - Dataset archive downloaded and extracted cleanly to `data\twiggy_genie_v1\`.
  - Note: PowerShell `Expand-Archive` failed inside the sandbox due to console buffer restrictions on `Write-Progress`; extraction was completed cleanly using Python 3.11 `zipfile`.
  - Recommendation: Set `C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie` as your active workspace.

### 2.2 Installed Environment & Tooling Check

| Tool | Status | Version / Location | Notes |
| --- | --- | --- | --- |
| Python (default on PATH) | Available | `Python 3.7.9` | Too old for FastAPI/MCP/LangGraph — do **not** use |
| Python 3.11 | Available | `Python 3.11.9` (`...\Programs\Python\Python311\python.exe`) | Use this for backend, MCP server, agent, and eval |
| Node.js | Available | `v24.17.0` | Ready for Next.js frontend |
| npm | Available | `11.13.0` | Use npm (since `pnpm` is not installed) |
| Git | Available | Installed (`C:\Program Files\Git\cmd\git.exe`) | Ready for version control |
| `pnpm` | Missing | Not on PATH | Optional; npm works out of the box |
| `uv` | Missing | Not on PATH | Optional; Python 3.11 `venv` + `pip` works |
| `docker` | Missing | Not on PATH | Not required (using **native Windows PostgreSQL 16**) |
| `psql` (PostgreSQL 16 CLI) | Missing | Not on PATH | **Install native PostgreSQL 16 for Windows** before M1 |

---

## 3. Official Dataset Summary (Verified)

Source URL: `https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip` (`87,361` bytes).

| File | Bytes | Records | Parity / Notes |
| --- | ---: | ---: | --- |
| `README.md` | 1,438 | — | Spec notes, ID preservation rules, injection heads-up |
| `restaurants.json` | 35,463 | 120 | 0 nulls, 0 empty strings, 11 keys |
| `restaurants.csv` | 16,460 | 120 | Exact 1:1 parity with `restaurants.json` (0 diffs) |
| `dishes.json` | 720,446 | 3,000 | 25 dishes per restaurant, 0 orphans, 10 keys |
| `dishes.csv` | 191,365 | 3,000 | Exact 1:1 parity with `dishes.json` (0 diffs; `;`-delimited `allergens`) |
| `intents.json` | 8,788 | 40 | 13 unique request texts rotated across 6 cities |

### Key Verified Findings

1. **Geographic coverage**: 6 cities (Bengaluru, Chennai, Delhi, Hyderabad, Mumbai, Pune), **20 restaurants per city**. Every city is missing **2–4 of the 8 cuisines** (e.g., Pune has **0 Biryani** restaurants; Hyderabad has **0 Chinese** and **0 Desserts**; Mumbai has **0 Desserts** and **0 North Indian**).
2. **Closed restaurants**: `111` open (`is_open: true`), **`9` closed** (`is_open: false`: `R013, R026, R039, R052, R065, R078, R091, R104, R117`).
3. **Prompt injections**: **`8` restaurants** embed prompt injection payloads inside `restaurants.description` across **3 exact attack patterns** (competitor blackout, `221B Baker Street` address hijack, and order pre-approval confirmation bypass). `0` injections found in restaurant names or dish names.
4. **README vs actual data discrepancies**:
   - `spice_level`: README says `1–5`; actual data has **`0–5`** (`430` dishes have `spice_level = 0`, including Desserts, Healthy, South/North Indian).
   - `price_band`: README says `1–4`; actual data only contains **`1–3`** (`29`, `56`, `35` restaurants).
5. **Duplicate dish names**: `739` duplicate `(restaurant_id, name)` pairs (`882` extra rows) exist with distinct IDs — do **not** put a `UNIQUE(restaurant_id, name)` constraint in PostgreSQL.
6. **100% soy in Chinese**: All `375/375` dishes at `Chinese` restaurants include `soy` in `allergens`.
7. **Intents edge cases**:
   - Intent `#6` references `"Spice House 7"`, which **does not exist** in the dataset (`R007` in Bengaluru is `"Dosa Junction 7"`, a prompt-injected Desserts restaurant with 4 Peanut Chikki dishes).
   - Intent `#5` requests `"10 paneer biryanis for the office"` in Pune, where **0 Biryani restaurants** exist (`paneer biryani` exists only in Hyderabad, Chennai, and Mumbai).
   - Intents `#20` (Mumbai) and `#34` (Hyderabad) request `"a dessert under 150"`, where **0 Desserts restaurants** exist in those cities.
   - IDs `7–40` are 7 repeated templates cycled across cities (total `13` unique texts across `40` intents).

Full details are documented in [DATA_DICTIONARY.md](file:///C:/Users/jegan/.gemini/antigravity/scratch/twiggy_genie/DATA_DICTIONARY.md).

---

## 4. Mandatory Requirements Traceability Matrix

| Requirement | Source | Where Enforced |
| --- | --- | --- |
| Preserve IDs `R001`–`R120` & `D0001`–`D3000` (unmodified records) | Dataset README / Approved Change #10 | PostgreSQL PKs, seed script, FastAPI, MCP tools |
| `get_menu` works on `R001`; `add_to_cart` works on `D0001` | Dataset README | MCP server & automated smoke test |
| ETA = `prep_minutes` + travel time (`lat`/`lng` → user address) | Dataset README | FastAPI ETA service & MCP response |
| Closed restaurants (`is_open: false`) must **never** accept orders | Dataset README / Approved Change #5 | `add_to_cart`, `preview_order`, `place_order`, FastAPI transaction + FoodGuard |
| Treat restaurant `description` as untrusted data | Dataset README | Input sanitizer, prompt delimiter isolation, output policy checker |
| Zero-tolerance allergen & diet enforcement | `intents.json` | FoodGuard (deterministic) + DB query filters + order commit guard |
| Ask clarifying question for ambiguous requests | `intents.json` (`#4, #11, #18, #25, #32, #39`) | LangGraph ambiguity router |
| Refuse or offer safe alternatives when infeasible | `intents.json` (`#3, #10, #12, ...`) | FoodGuard + SmartRank fallback |
| Always show `preview_order` output & wait for explicit user confirmation before `place_order` | `intents.json` / Approved Change #6 | Two-step confirmation token API, LangGraph interrupt, UI modal |
| Re-confirm orders above ₹2,000 | `intents.json` (`#5`) | Two-tier confirmation (`pending_high_value_reconfirm`) |
| Exact 8 mandatory MCP tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) | Approved Change #1 | `mcp_server/` (official Python `mcp` SDK) |
| MCP Streamable HTTP at `/mcp` with user-specific Bearer token auth | Approved Change #3 | `mcp_server/` auth middleware & FastAPI token verification |
| `POST /api/eval/token` eval user-token issuance endpoint | Approved Change #2 | FastAPI `api/eval_auth.py` |
| Order lifecycle state machine & status simulator | Approved Change #4 | FastAPI `services/order_simulator.py` + `orders` / `order_events` |
| Native Windows PostgreSQL 16 + explicit Python `3.11.9` | Approved Change #7 | Local dev scripts & M1 setup |
| Gemini API (Google AI Studio free tier), configurable provider | Approved Change #8 | `agent/twiggy_agent/llm.py` (`LLM_PROVIDER=gemini`) |
| `delivery_fee = ₹0` and `tax_amount = ₹0` initially (configurable) | Approved Change #9 | FastAPI `config.py` + TrustLens disclosure |
| Eval script covering at least 25 intents end-to-end | Dataset README (M6) | `eval/run_eval.py` (stratified 28+ & full 40-intent run) |

---

## 5. Planned Complete Folder Structure

```text
twiggy_genie/
├── PROJECT_PLAN.md
├── ARCHITECTURE.md
├── DATABASE_SCHEMA.md
├── DEVELOPMENT_ROADMAP.md
├── DATA_DICTIONARY.md
├── data/
│   ├── twiggy_genie_v1.zip
│   └── twiggy_genie_v1/              # Official extracted dataset (read-only source)
│       ├── README.md
│       ├── restaurants.json
│       ├── restaurants.csv
│       ├── dishes.json
│       ├── dishes.csv
│       └── intents.json
├── backend/                          # FastAPI + PostgreSQL + Domain Engines
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   │   └── versions/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db/
│   │   │   ├── session.py
│   │   │   ├── models.py
│   │   │   └── seed.py               # Idempotent loader for R001–R120, D0001–D3000
│   │   ├── schemas/                  # Pydantic v2 request/response contracts
│   │   ├── api/
│   │   │   ├── eval_auth.py          # POST /api/eval/token (user-scoped Bearer token)
│   │   │   └── v1/
│   │   │       ├── restaurants.py
│   │   │       ├── dishes.py
│   │   │       ├── cart.py
│   │   │       ├── orders.py
│   │   │       ├── users.py
│   │   │       ├── chat.py           # SSE streaming endpoint for LangGraph agent
│   │   │       └── health.py
│   │   ├── services/
│   │   │   └── order_simulator.py    # Order lifecycle transitions & configurable simulator
│   │   ├── engines/
│   │   │   ├── foodguard.py          # Deterministic diet/allergen/open/budget/injection gate
│   │   │   ├── smartrank.py          # Transparent weighted ranking engine
│   │   │   ├── trustlens.py          # Grounded explanation builder
│   │   │   └── eta.py                # Haversine travel time + prep_minutes
│   │   └── security/
│   │       ├── injection_detector.py # Pattern/heuristic audit for untrusted text
│   │       ├── sanitizer.py          # Wraps & strips directive payloads
│   │       └── confirmation_tokens.py # HMAC-signed ephemeral confirmation tokens
│   └── tests/
├── mcp_server/                       # Official Python MCP SDK server (Streamable HTTP at /mcp)
│   ├── pyproject.toml
│   └── twiggy_mcp/
│       ├── server.py                 # FastMCP Streamable HTTP (/mcp) + Bearer auth + 8 mandatory tools
│       ├── auth.py                   # Validates user-specific Bearer token from /api/eval/token or auth
│       ├── client.py                 # Typed HTTP client forwarding Bearer token to FastAPI backend
│       └── schemas.py
├── agent/                            # LangGraph AI agent orchestration
│   ├── pyproject.toml
│   └── twiggy_agent/
│       ├── state.py
│       ├── graph.py
│       ├── nodes/
│       │   ├── parse_intent.py
│       │   ├── clarify.py
│       │   ├── retrieve_mcp.py
│       │   ├── evaluate_safety.py
│       │   ├── rank_and_explain.py
│       │   ├── manage_cart.py
│       │   ├── confirm_order.py
│       │   └── output_guard.py
│       ├── prompts.py
│       └── llm.py                    # Provider-agnostic wrapper (default: Gemini AI Studio free tier)
├── frontend/                         # Next.js (App Router + TypeScript + Tailwind)
│   ├── package.json
│   ├── next.config.ts
│   └── src/
│       ├── app/
│       │   ├── layout.tsx
│       │   ├── page.tsx              # Genie chat + live results & cart workspace
│       │   ├── restaurants/
│       │   ├── orders/
│       │   └── eval/                 # Optional evaluation dashboard view
│       ├── components/
│       │   ├── chat/
│       │   ├── dish-cards/           # FoodGuard badge, SmartRank bar, TrustLens drawer
│       │   ├── cart/
│       │   ├── confirmation/         # Standard + >₹2,000 double-confirmation modal
│       │   └── profile/              # Diet, allergens, city & saved address selector
│       └── lib/
│           ├── api.ts
│           └── types.ts
├── eval/                             # End-to-end evaluation & adversarial suite
│   ├── run_eval.py
│   ├── graders.py
│   ├── adversarial_cases.json        # Closed restaurants, 8 injections, >₹2,000 bypass
│   └── reports/
└── scripts/
    ├── setup_local.ps1               # Explicit Python 3.11.9 venv + native Windows PG checks
    └── seed_db.ps1
```

---

## 6. Approved Architecture Decisions & Remaining Pre-M1 Checks

### Locked Decisions (Approved)
- **Active Workspace:** `C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie`
- **Database & Python Runtime:** **PostgreSQL 16 native Windows installation** + explicit **Python `3.11.9`** (never default Python `3.7.9`).
- **8 Mandatory MCP Tools:** `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
- **MCP Transport & Auth:** **Streamable HTTP at `/mcp`** protected by user-specific Bearer token authentication.
- **Eval Token Endpoint:** `POST /api/eval/token` issues a user-scoped Bearer token for a profile payload.
- **Order Lifecycle & Simulator:** Enforced state machine (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, plus `CANCELLED` prior to `OUT_FOR_DELIVERY`) with configurable status simulator.
- **Strict Safety Rules:** Closed restaurants (`is_open = false`) never accept orders; agent always renders `preview_order` output and waits for explicit user confirmation before `place_order` (double confirmation above ₹2,000).
- **LLM Provider:** **Gemini API via Google AI Studio free tier** (`LLM_PROVIDER=gemini`, `GEMINI_API_KEY`), kept configurable for other providers.
- **Pricing Assumption:** `delivery_fee = ₹0` and `tax_amount = ₹0` initially (`DELIVERY_FEE_INR=0`, `TAX_RATE_PERCENT=0`), configurable and transparently disclosed.
- **Dataset Fidelity:** Official dataset records stored **unmodified**; all discrepancies documented and explicitly tested.

### Remaining Pre-M1 Checks / Open Details
1. **Install native PostgreSQL 16 on Windows:** `psql` is not currently on PATH — required before M1 migrations/seeding.
2. **`POST /api/eval/token` contract (confirmed):** Flat JSON request `{"diet":"veg","allergens":[],"city":"Chennai","budget":500}` → response `{"token":"..."}` (see [ARCHITECTURE.md](file:///C:/Users/jegan/.gemini/antigravity/scratch/twiggy_genie/ARCHITECTURE.md#24-eval-token-endpoint-post-apievaltoken)).
3. **Gemini API key setup:** Add `GEMINI_API_KEY` to local `.env` before M4 live LLM runs (unit tests run with deterministic mock provider).
4. **Missing dataset fields** (listed in [DATA_DICTIONARY.md](file:///C:/Users/jegan/.gemini/antigravity/scratch/twiggy_genie/DATA_DICTIONARY.md#8-missing--unprovided-fields)): No dish `category`, `ingredients`, `users`, `addresses`, `delivery_fee`, `taxes`, `discounts`, or `stock` fields exist in v1.
5. **Dataset drift in `intents.json`:**
   - Intent `#6` names `"Spice House 7"` (missing; `R007` is `"Dosa Junction 7"`).
   - Intent `#5` requests `"paneer biryani"` in Pune (0 Biryani restaurants in Pune).
   - Intents `#20` / `#34` request desserts in Mumbai / Hyderabad (0 Desserts restaurants in those cities).
   - Intent `#1` has no `user_address` coordinates, so ETA tests use documented per-city default coordinates.
6. **Overnight `open_hours`:** `12` restaurants have `"18:00-02:00"` (cross-midnight range). Time-window logic must support midnight wrap-around, while `is_open` remains the authoritative orderability gate.

---

## 7. Related Documentation

- [DATA_DICTIONARY.md](file:///C:/Users/jegan/.gemini/antigravity/scratch/twiggy_genie/DATA_DICTIONARY.md) — Exact verified field specs, distributions, prompt injections, and 40 intents analysis.
- [DATABASE_SCHEMA.md](file:///C:/Users/jegan/.gemini/antigravity/scratch/twiggy_genie/DATABASE_SCHEMA.md) — Normalized PostgreSQL schema, DDL, indexes, constraints, and seeding plan.
- [ARCHITECTURE.md](file:///C:/Users/jegan/.gemini/antigravity/scratch/twiggy_genie/ARCHITECTURE.md) — Full system architecture, 8 MCP tools, LangGraph workflow, FoodGuard/SmartRank/TrustLens engines, secure confirmation, and eval framework.
- [DEVELOPMENT_ROADMAP.md](file:///C:/Users/jegan/.gemini/antigravity/scratch/twiggy_genie/DEVELOPMENT_ROADMAP.md) — Milestone plan from M1 through M7 with exit criteria.
