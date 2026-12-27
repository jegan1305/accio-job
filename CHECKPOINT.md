# Twiggy Genie — Checkpoint (2026-12-27)

## Completed Milestones
- **M1 (Approved):** Native Windows PostgreSQL 16 schema, Alembic migrations (`0002_widen_audit_source_entity (head)`), idempotent seeding, and official unmodified dataset (`120` restaurants, `3,000` dishes, `0` orphans, `9` closed, `430` `spice_level = 0`, `739` duplicate name pairs, `8` flagged injections, `6` demo users).
- **M2 (Approved):** FastAPI Commerce API (`v0.4.0`), deterministic FoodGuard (`eggetarian` → `egg` normalization, `strictest_diet()`), SmartRank (aligned with `ARCHITECTURE.md` and saved `default_budget`), TrustLens, server-side ETA, flat `POST /api/eval/token`, hashed snapshot-bound confirmation tokens (two-step above `₹2,000`), `SELECT ... FOR UPDATE` row locking, and `OrderSimulatorWorker` in FastAPI lifespan.
- **M3 (Approved):** Official Python MCP SDK (`mcp 1.30.0`) Streamable HTTP server at `/mcp` with PostgreSQL `auth_tokens` Bearer auth, `Mcp-Session-Id` tenant ownership check, and **exact 8 tools** (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`). `high_value_ack` removed from `place_order` and forbidden (`extra="forbid"`) across all tools.
- **M4 (Approved):** LangGraph `StateGraph` (`agent/twiggy_agent/`), official `google-genai` Gemini adapter using `aio.models.generate_content_stream` (with `429`/`5xx` exponential backoff + jitter) and `mock` mode, authenticated `/mcp` Streamable HTTP client reusing all 8 tools, tenant-isolated **in-memory** `ConversationStore` (non-persistent across restarts and not shared across multi-worker processes), prompt-injection defense (`scan_user_message`, `<untrusted_restaurant_data>`, `StreamingOutputPolicyGuard` 128-char holdback buffer + `apply_output_policy_guard`), and SSE streaming endpoint at `POST /api/v1/chat`.
- **M5 (Approved):** Next.js 15 + TypeScript + Tailwind CSS v4 frontend (`frontend/`) with `/` Genie Chat (SSE streaming, visible MCP tool calls, inline FoodGuard/SmartRank/TrustLens dish cards, live cart drawer, two-step confirmation modal), `/restaurants` catalog explorer (`OPEN`/`CLOSED` badges from DB, sanitized untrusted text pills, menu viewer), and `/orders` tracker (lifecycle stepper, step simulator, cancel rules). Minimal CORS config added to FastAPI (`CORS_ALLOWED_ORIGINS`).
- **M6 (Approved):** Reproducible evaluation harness (`eval/run_eval.py`, `eval/graders.py`, `eval/adversarial_cases.json`) executing all **40 official intents + 14 adversarial cases = 54 cases** live against FastAPI + `/mcp` + `/api/v1/chat` + PostgreSQL 16, persisting `eval_runs` / `eval_results` rows, writing JSON + Markdown reports under `eval/reports/`, with official-intents-only tool-call and projected Gemini cost metrics clearly separated.
- **M7 (Complete — Awaiting Final Review):** Finalized `README.md`, architecture & workflow diagrams (`docs/ARCHITECTURE_DIAGRAMS.md`), live demo script (`docs/DEMO_SCRIPT.md`), submission checklist (`docs/SUBMISSION_CHECKLIST.md`), clean setup/build/smoke verification, secret hygiene audit, and final clean archive (`twiggy_genie_M7_final_submission.zip`).

## Last Verified Status
- **End-to-End Evaluation (`python -m eval.run_eval`, run ID `c2d0597d-d4af-4014-99c0-58383fc95517`):** `54/54` passed (`40/40` official intents, `14/14` adversarial), `100.00%` safety pass rate, `0` constraint violations, avg `5.85` agent tool calls/task (**official intents only**, n=40), avg `2.67` agent tool calls across chat-invoking adversarial cases (n=3/14; other 11 are `N/A`), avg `4.86` direct API/MCP probes across adversarial cases (n=14/14, `68` total), avg `473.3 ms` official-intent latency (p95 `724.0 ms`), avg `684.4 ms` across all 54 cases, actual cost `$0.000000` (`mock` mode), projected Gemini 2.5 Flash cost `$0.000385`/official intent (`$0.015382` total for `40` official intents; adversarial suite excluded).
- **Backend pytest (M1–M6 against live PostgreSQL 16):** `68 passed, 0 failed, 0 skipped in 33.27s` (0 warnings; includes 3 M7 SSE completion/error regression tests).
- **Frontend verification (`frontend/`):** `npm ci`, `npm run lint` (`tsc --noEmit`), and `npm run build` (`Next.js 15.5.31`) all passed cleanly (`0` errors).
- **Full-stack E2E smoke (`scripts/e2e_m5_smoke.py`):** Passed end-to-end against production frontend (`next start`) + FastAPI backend in `mock` mode (`CLEANUP OK`, `FULL-STACK E2E PASSED!`, exit code `0`).
- **Dataset parity (`python -m app.db.verify`):** `dataset_parity: true`, `modified_descriptions: []`.
- **Clean review archive:** `C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie_M7_final_submission.zip`.

## Resume & Verification Commands (PowerShell)
```powershell
# Backend tests + dataset parity
Set-Location "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\backend"
C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\.venv\Scripts\python.exe -m pytest -v
C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\.venv\Scripts\python.exe -m app.db.verify

# Frontend clean install, typecheck & build
Set-Location "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\frontend"
npm ci
npm run lint
npm run build

# Repeatable full-stack E2E smoke test (requires live :8000 backend and :3000 frontend)
C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\.venv\Scripts\python.exe "C:\Users\jegan\.gemini\antigravity\scratch\twiggy_genie\scripts\e2e_m5_smoke.py"
```

## Notes
- No Git repository is currently initialized in `twiggy_genie`.
- `.env` is saved locally on disk (never included in review ZIPs; keys include `DATABASE_URL`, `DATASET_DIR`, `DELIVERY_FEE_INR`, `TAX_RATE_PERCENT`, `ORDER_SIMULATOR_ENABLED`, `ORDER_SIM_STEP_SECONDS`, `EVAL_TOKEN_ENDPOINT_ENABLED`, `EVAL_TOKEN_TTL_SECONDS`, `CORS_ALLOWED_ORIGINS`, `LLM_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`).
- `ConversationStore` is process-local in-memory only (not persistent across restarts; not shared across multiple worker processes).
- **Next step:** Final user review and approval of Milestone 7 before submitting `twiggy_genie_M7_final_submission.zip`.
