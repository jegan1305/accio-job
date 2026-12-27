# Twiggy Genie — Architecture & Workflow Diagrams

> Final Milestone 7 reference diagrams matching the verified M1–M6 implementation.

---

## 1. System Architecture

```mermaid
flowchart LR
    U["User (Browser)"] --> FE["Next.js 15 Frontend\n(App Router, TS, Tailwind v4)\n/, /restaurants, /orders"]
    FE -->|"REST + CORS\nBearer Token"| API["FastAPI Backend\nAuthoritative Commerce API\n(port 8000)"]
    FE -->|"SSE Stream\nPOST /api/v1/chat"| API
    FE -->|"Explicit User Confirm\nPOST /api/v1/orders/confirm"| API

    API --> AG["LangGraph AI Agent\nStateGraph + Guardrails\n(in-memory ConversationStore)"]
    AG -->|"Streamable HTTP /mcp\nBearer Token + Session Binding"| MCP["Official Python MCP Server\n(mcp 1.30.0 — Exact 8 Tools)"]
    MCP -->|"Forwarded Bearer Token\nTyped Internal Calls"| API

    AG -.->|"google-genai\ngenerate_content_stream\n(or mock mode)"| LLM["Gemini 2.5 Flash\nGoogle AI Studio Free Tier"]

    API --> ENG["Deterministic Engines\nFoodGuard | SmartRank\nTrustLens | ETA"]
    API --> SEC["Security Layer\nAuth Tokens | Confirmation Tokens\nInjection Detector | Sanitizer"]
    API --> SIM["OrderSimulatorWorker\n(FastAPI Lifespan)\nSELECT FOR UPDATE"]
    API --> DB[("PostgreSQL 16.16\n120 Restaurants | 3,000 Dishes\nauth_tokens | carts | orders\nsecurity_audit_logs | eval_runs")]

    EVAL["M6 Eval Harness\neval/run_eval.py\n40 Intents + 14 Adversarial"] -->|"POST /api/eval/token"| API
    EVAL -->|"POST /api/v1/chat"| API
    EVAL -->|"Direct REST & /mcp Probes"| MCP
```

---

## 2. LangGraph Agent Workflow (`agent/twiggy_agent/graph.py`)

Exact compiled `StateGraph` topology used by `POST /api/v1/chat` (SSE events: `status`, `tool_call`, `candidates`, `preview`, `token`, `order`, `done`):

```mermaid
flowchart TD
    START([START]) --> LOAD["load_profile_and_context\n(in-memory ConversationStore)"]
    LOAD --> PARSE["parse_intent\n(scan_user_message + hybrid parser)"]

    PARSE -->|"clarify"| CLARIFY["ask_clarifying_question"]
    PARSE -->|"direct_action\n(cart/track/cancel/confirm)"| DIRECT["handle_direct_mcp_action\n(/mcp tools)"]
    PARSE -->|"retrieve"| RET["retrieve_via_mcp\n(search_restaurants, get_menu)"]

    RET --> FG["foodguard_gate\n(deterministic diet, allergen,\nclosed, budget, ETA checks)"]
    FG -->|"refuse"| REF["refuse_and_suggest_alternatives"]
    FG -->|"rank"| SR["smartrank_and_trustlens\n(0-100 score + explanations)"]

    SR -->|"browse"| COMP["compose_response\n(Gemini stream / mock)"]
    SR -->|"order"| PREP["prepare_cart_and_preview\n(add_to_cart, preview_order)"]
    PREP --> WAIT["show_preview_and_wait\n(mandatory confirmation pause)"]

    CLARIFY --> GUARD["output_policy_guard\n(StreamingOutputPolicyGuard\n128-char holdback buffer)"]
    DIRECT --> GUARD
    REF --> GUARD
    COMP --> GUARD
    WAIT --> GUARD
    GUARD --> END([END])
```

---

## 3. Secure Order Confirmation & High-Value Workflow (`> ₹2,000`)

```mermaid
sequenceDiagram
    actor User
    participant FE as Next.js Frontend
    participant API as FastAPI Commerce API
    participant MCP as MCP Server (/mcp)
    participant AG as LangGraph Agent
    participant DB as PostgreSQL 16

    User->>FE: "Order 7 masala dosa from R001"
    FE->>API: POST /api/v1/chat (Bearer token)
    API->>AG: Invoke StateGraph
    AG->>MCP: add_to_cart("D0001", 7)
    MCP->>API: POST /api/v1/cart/items (FoodGuard + is_open)
    API->>DB: Insert cart item
    AG->>MCP: preview_order()
    MCP->>API: POST /api/v1/orders/preview
    API->>DB: Store hashed, snapshot-bound OrderConfirmation (pending)
    API-->>FE: SSE preview + done (pending_confirmation, total=₹2,401)
    Note over AG,MCP: Agent stops here. Cannot confirm or forge high_value_ack.

    User->>FE: Click "Confirm Order" (Step 1)
    FE->>API: POST /api/v1/orders/confirm (token)
    API->>DB: Mark Step 1 ack; total > ₹2,000 -> awaiting 2nd confirm
    API-->>FE: HTTP 202 (HIGH_VALUE_RECONFIRM_REQUIRED)

    User->>FE: Click "Confirm High-Value Order ₹2,401" (Step 2)
    FE->>API: POST /api/v1/orders/confirm (token, high_value_ack=true)
    API->>DB: Verify snapshot hash, mark confirmed, atomic order commit
    API-->>FE: HTTP 201 Created (status=PLACED)
```

---

## 4. Order Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> PLACED: Explicit confirm (twice if > ₹2,000)
    PLACED --> ACCEPTED: Simulator tick / simulate-step
    ACCEPTED --> PREPARING: Simulator tick / simulate-step
    PREPARING --> OUT_FOR_DELIVERY: Simulator tick / simulate-step
    OUT_FOR_DELIVERY --> DELIVERED: Final simulator step

    PLACED --> CANCELLED: cancel_order (FOR UPDATE)
    ACCEPTED --> CANCELLED: cancel_order (FOR UPDATE)
    PREPARING --> CANCELLED: cancel_order (FOR UPDATE)

    DELIVERED --> [*]
    CANCELLED --> [*]
```

- Cancellation is **rejected with `409 ORDER_NOT_CANCELLABLE`** once an order reaches `OUT_FOR_DELIVERY`, `DELIVERED`, or `CANCELLED`.
- Both `cancel_order` and `simulate-step` acquire PostgreSQL `SELECT ... FOR UPDATE` row locks; `OrderSimulatorWorker` uses `FOR UPDATE SKIP LOCKED` on independent DB sessions.

---

## 5. Defense-in-Depth Security Boundaries

```mermaid
flowchart TB
    L1["Layer 1: Authentication & Tenant Isolation\nSHA-256 Bearer tokens (auth_tokens)\nMcp-Session-Id user binding | Cross-user 403"]
    L2["Layer 2: Prompt-Injection Defense\nRaw DB preserved | restaurant_security_flags (8 payloads)\nSanitizer + untrusted XML wrapper + scan_user_message"]
    L3["Layer 3: Deterministic FoodGuard & Commerce Rules\nstrictest_diet() | eggetarian -> egg | zero allergen tolerance\n9 closed restaurants blocked (409) | server-side ETA & prices"]
    L4["Layer 4: Confirmation & MCP Tool Boundary\nExact 8 tools | high_value_ack forbidden in MCP schema\nHashed snapshot-bound tokens | 2-step confirm > ₹2,000"]
    L5["Layer 5: Streaming Output Policy Guard\nStreamingOutputPolicyGuard (128-char holdback buffer)\nBlocks blackout claims, hijack addresses, pre-approval & secret leaks"]

    L1 --> L2 --> L3 --> L4 --> L5
```
