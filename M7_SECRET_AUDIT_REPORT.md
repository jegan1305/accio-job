# Twiggy Genie — Milestone 7 Secret & Final Submission Audit Report

- **Audit Date (UTC):** 2026-12-27
- **Target Project:** `twiggy_genie` (current verified working tree)
- **Final Submission ZIP:** `twiggy_genie_M7_final_submission.zip` (rebuilt & independently verified)
- **Overall Status:** **PASS**

> No real API keys, tokens, database passwords, full `DATABASE_URL` values, or private keys are printed in this report or included in the final submission ZIP.

---

## 1. Per-Check Audit Results

| # | Audit Check | Status | Verified Result |
| ---: | --- | :---: | --- |
| 1 | `.env.example` UTF-8 encoding & placeholder | **PASS** | Clean UTF-8 **without BOM**, zero mojibake (`—` and `₹0` verified), uses `DATABASE_URL=postgresql+psycopg://YOUR_DB_USER:YOUR_DB_PASSWORD@localhost:5432/twiggy_genie` (identical in source and ZIP) |
| 2 | Source tree secret scan (`116` text files + `1` binary archive) | **PASS** | `0` critical secret hits |
| 3 | Independent ZIP secret scan (`116` text files + `1` binary archive) | **PASS** | `0` critical secret hits |
| 4 | Exact local `DATABASE_URL` leakage check (source + ZIP) | **PASS** | `0` matches in source tree; `0` matches in final ZIP |
| 5 | Source ↔ ZIP exact hash sync | **PASS** | `only_in_source: []`, `only_in_zip: []`, `modified_files: []` |
| 6 | ZIP CRC integrity (`zipfile.testzip()`) | **PASS** | `corrupt_member: null` — opens and decompresses cleanly |
| 7 | Official dataset archive preservation | **PASS** | `data/twiggy_genie_v1.zip` SHA-256 identical (`c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f`) |
| 8 | Forbidden entries inside ZIP | **PASS** | `0` hits (`.env`, `.env.local`, `.venv`, `node_modules`, `.next`, `.git`, `.pytest_cache`, `__pycache__`, `*.pyc`, `*.pyo`, `*.tsbuildinfo`, `*.log`) |
| 9 | Required project files inside ZIP | **PASS** | `24/24` present (`0` missing) |
| 10 | `.gitignore` rules inside ZIP | **PASS** | Covers both `.env` and `*.tsbuildinfo` |
| 11 | `backend/app/config.py` & `backend/alembic.ini` fallback review | **PASS** | Local dev fallback `postgres:postgres@localhost:5432/twiggy_genie` only (no real credentials); overridden at runtime by `DATABASE_URL` via `Settings` and `backend/alembic/env.py:18-19` |

---

## 2. Database Credential & Informational Matches (Non-Secret)

| File | Line | Rule | Classification | Real Credential? |
| --- | ---: | --- | --- | :---: |
| `.env.example` | 5 | `db_url_with_creds` | Explicit placeholder (`YOUR_DB_USER:YOUR_DB_PASSWORD@localhost`) | **No** |
| `backend/app/config.py` | 20 | `db_url_with_creds` | Local dev default fallback (`postgres:postgres@localhost`) | **No** |
| `backend/alembic.ini` | 5 | `db_url_with_creds` | Local dev default fallback (`postgres:postgres@localhost`; overridden by `alembic/env.py`) | **No** |
| `README.md` | 106 | `db_url_with_creds` | Documentation placeholder (`postgres:<password>@localhost`) | **No** |
| `backend/tests/test_m2_api_and_security.py` | 126 | `hardcoded_bearer_token` | Synthetic invalid-token negative test fixture | **No** |
| `backend/tests/test_m4_agent.py` | 222 | `hardcoded_bearer_token` | Synthetic dummy string inside output-policy-guard redaction unit test | **No** |
| `eval/run_eval.py` | 603 | `hardcoded_bearer_token` | Synthetic forged-token adversarial probe fixture | **No** |
| `M7_SECRET_AUDIT_REPORT.md` | 16 | `db_url_with_creds` | Explicit placeholder quoted in this report | **No** |

---

## 3. Excluded Secrets & Generated Artifacts

| Category | Excluded Count | Present in Final ZIP? |
| --- | ---: | :---: |
| `.env` / `.env.local` (local `.env` has `11` keys; `GEMINI_API_KEY` empty) | `1` | **No (`0`)** |
| `.venv/` | `11,315` | **No (`0`)** |
| `node_modules/` | `13,554` | **No (`0`)** |
| `.next/` | `128` | **No (`0`)** |
| `.git/` | `18` | **No (`0`)** |
| `.pytest_cache/` & `__pycache__/` | `68` | **No (`0`)** |
| `*.pyc`, `*.pyo`, `*.tsbuildinfo` (`frontend/tsconfig.tsbuildinfo`) | `1` | **No (`0`)** |
| `*.log` | `0` | **No (`0`)** |

---

## 4. Prior Verified Runtime Status (Unchanged — No Application Logic Modified)
- **Backend pytest (M1–M6 vs live PostgreSQL 16):** `68 passed, 0 failed, 0 skipped in 33.27s` (`0` warnings)
- **Dataset parity (`python -m app.db.verify`):** `dataset_parity: true`, `modified_descriptions: []`
- **Frontend lint & build (`frontend/`):** `npm run lint` (`tsc --noEmit`) and `npm run build` (`Next.js 15.5.31`) exit `0`
- **Production full-stack E2E (`scripts/e2e_m5_smoke.py`):** exit `0`, `CLEANUP OK`, `FULL-STACK E2E PASSED!`
- **M6 evaluation (`eval_runs` ID `c2d0597d-d4af-4014-99c0-58383fc95517`):** `54/54` (`100.00%`), `0` constraint violations

---

## 5. Non-Blocking Notes / Known Limitations
1. **Mock-mode evaluation:** `GEMINI_API_KEY` is intentionally empty in local `.env`; live Gemini streaming latency and free-tier `429` throttling require setting `GEMINI_API_KEY`.
2. **In-memory `ConversationStore`:** Multi-turn chat state is process-local in-memory only (non-persistent across restarts and not shared across multiple worker processes).
3. **Local dev DB fallback:** `backend/app/config.py:20` and `backend/alembic.ini:5` retain `postgres:postgres@localhost` for local dev convenience; production deployments must set `DATABASE_URL`.
4. **Local `.env` password strength:** Consider using a longer random DB password locally if the workstation is shared.
5. **No Git commit or push performed:** Repository state left untouched pending user review.
