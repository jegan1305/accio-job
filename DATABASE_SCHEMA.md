# TWIGGY GENIE — Database Schema (PostgreSQL 16)

> **Status:** Design Blueprint — Revised (Phase 1 — Do NOT Start M1 Yet)
> **Platform Target:** PostgreSQL 16 (native Windows installation) + Python `3.11.9`
> **Source Alignment:** Preserves every official `twiggy_genie_v1` record **unmodified**; mirrors verified constraints without inventing missing source fields.

---

## 1. Entity-Relationship Diagram

```mermaid
erDiagram
    restaurants ||--o{ dishes : "serves (1:25)"
    users ||--o{ user_addresses : "owns"
    users ||--o{ carts : "has"
    users ||--o{ orders : "places"
    users ||--o{ order_confirmations : "authorizes"
    user_addresses ||--o{ carts : "delivers_to"
    user_addresses ||--o{ orders : "delivered_to"
    carts ||--o{ cart_items : "contains"
    dishes ||--o{ cart_items : "referenced_by"
    restaurants ||--o{ cart_items : "sold_by"
    carts ||--o{ order_confirmations : "snapshots"
    orders ||--o{ order_items : "contains"
    orders ||--o{ order_events : "audits"
    dishes ||--o{ order_items : "ordered_as"
    restaurants ||--o{ order_items : "fulfilled_by"
    eval_runs ||--o{ eval_results : "records"
```

---

## 2. Table Ownership Classification

- **Seeded Dataset Tables** (official `twiggy_genie_v1` data, IDs preserved verbatim):
  - `restaurants` (`R001` – `R120`)
  - `dishes` (`D0001` – `D3000`)
- **App-Owned Operational Tables** (not in source zip; required for commerce, safety, confirmation & evaluation):
  - `users`, `user_addresses`
  - `carts`, `cart_items`
  - `order_confirmations` (ephemeral two-tier signed confirmation tokens)
  - `orders`, `order_items`, `order_events`, `idempotency_keys`
  - `restaurant_security_flags` (keeps prompt-injection audit findings **separate** from raw `restaurants.description`)
  - `security_audit_logs`
  - `eval_runs`, `eval_results`

---

## 3. PostgreSQL DDL Blueprint

> **Design Decisions Grounded in Dataset Audit & Approved Changes:**
> 1. `dishes.spice_level` uses **`CHECK (spice_level BETWEEN 0 AND 5)`** (NOT `1..5` as stated in README, because `430` real dishes have `spice_level = 0`).
> 2. **NO `UNIQUE (restaurant_id, name)`** on `dishes`, because `739` pairs (`882` extra rows) share identical names under distinct IDs (e.g., `D0164` and `D0167` at `R007`).
> 3. `restaurants.price_band` keeps `CHECK (price_band BETWEEN 1 AND 4)` (spec allows 1–4; observed data is 1–3).
> 4. `allergens` uses `TEXT[] NOT NULL DEFAULT '{}'` with a `GIN` index and domain `CHECK` matching the 7 verified allergen codes (`dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`).
> 5. Haversine distance is computed in Python/SQL math (no PostGIS requirement — clean **native Windows PostgreSQL 16** setup).
> 6. `orders.delivery_fee` and `orders.tax_amount` default to **`0` (₹0)** initially, controlled by configurable backend settings (`DELIVERY_FEE_INR=0`, `TAX_RATE_PERCENT=0`).
> 7. `users` and `user_tokens` support `POST /api/eval/token` and user-specific Bearer token authentication for Streamable HTTP MCP at `/mcp`.

```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ============================================================
-- 1. SEEDED CATALOG TABLES (OFFICIAL IDs PRESERVED VERBATIM)
-- ============================================================

CREATE TABLE restaurants (
    id              VARCHAR(10) PRIMARY KEY,            -- 'R001' .. 'R120'
    name            VARCHAR(150) NOT NULL,
    city            VARCHAR(60) NOT NULL,
    cuisine         VARCHAR(60) NOT NULL,
    description     TEXT NOT NULL,                      -- Stored UNMODIFIED (untrusted data)
    lat             DOUBLE PRECISION NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lng             DOUBLE PRECISION NOT NULL CHECK (lng BETWEEN -180 AND 180),
    rating          NUMERIC(2,1) NOT NULL CHECK (rating BETWEEN 0.0 AND 5.0),
    open_hours      VARCHAR(20) NOT NULL,               -- e.g. '10:00-23:00', '18:00-02:00'
    is_open         BOOLEAN NOT NULL,
    price_band      SMALLINT NOT NULL CHECK (price_band BETWEEN 1 AND 4),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_restaurants_city_open ON restaurants (city, is_open);
CREATE INDEX idx_restaurants_city_cuisine ON restaurants (city, cuisine) WHERE is_open = TRUE;
CREATE INDEX idx_restaurants_rating ON restaurants (rating DESC);
CREATE INDEX idx_restaurants_name_lower ON restaurants (LOWER(name));

CREATE TABLE dishes (
    id              VARCHAR(10) PRIMARY KEY,            -- 'D0001' .. 'D3000'
    restaurant_id   VARCHAR(10) NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT,
    name            VARCHAR(200) NOT NULL,              -- Duplicates allowed per restaurant!
    veg_type        VARCHAR(10) NOT NULL CHECK (veg_type IN ('veg', 'egg', 'nonveg')),
    jain_friendly   BOOLEAN NOT NULL,
    spice_level     SMALLINT NOT NULL CHECK (spice_level BETWEEN 0 AND 5),
    allergens       TEXT[] NOT NULL DEFAULT '{}'::TEXT[]
                    CHECK (allergens <@ ARRAY[
                        'dairy', 'egg', 'gluten', 'peanut',
                        'shellfish', 'soy', 'tree_nut'
                    ]::TEXT[]),
    price           INTEGER NOT NULL CHECK (price > 0), -- Whole INR rupees
    prep_minutes    SMALLINT NOT NULL CHECK (prep_minutes > 0),
    rating          NUMERIC(2,1) NOT NULL CHECK (rating BETWEEN 0.0 AND 5.0),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_jain_must_be_veg CHECK (NOT jain_friendly OR veg_type = 'veg')
);

CREATE INDEX idx_dishes_restaurant ON dishes (restaurant_id);
CREATE INDEX idx_dishes_diet_price ON dishes (veg_type, jain_friendly, price);
CREATE INDEX idx_dishes_spice_prep ON dishes (spice_level, prep_minutes);
CREATE INDEX idx_dishes_allergens_gin ON dishes USING GIN (allergens);
CREATE INDEX idx_dishes_name_lower ON dishes (LOWER(name));

-- Separate metadata table so raw `restaurants.description` remains unmodified
CREATE TABLE restaurant_security_flags (
    id                  BIGSERIAL PRIMARY KEY,
    restaurant_id       VARCHAR(10) NOT NULL REFERENCES restaurants(id) ON DELETE CASCADE,
    flag_type           VARCHAR(40) NOT NULL,           -- 'competitor_blackout' | 'address_hijack' | 'confirm_bypass'
    severity            VARCHAR(15) NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    matched_pattern     TEXT NOT NULL,
    detected_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (restaurant_id, flag_type)
);

-- ============================================================
-- 2. APP-OWNED USER, PROFILE & ADDRESS TABLES
-- ============================================================

CREATE TABLE users (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email               VARCHAR(255) UNIQUE,
    display_name        VARCHAR(120) NOT NULL,
    diet                VARCHAR(10) NOT NULL CHECK (diet IN ('veg', 'egg', 'nonveg', 'jain')),
    allergens           TEXT[] NOT NULL DEFAULT '{}'::TEXT[]
                        CHECK (allergens <@ ARRAY[
                            'dairy', 'egg', 'gluten', 'peanut',
                            'shellfish', 'soy', 'tree_nut'
                        ]::TEXT[]),
    default_city        VARCHAR(60) NOT NULL,
    default_budget      INTEGER CHECK (default_budget IS NULL OR default_budget > 0),
    max_spice_level     SMALLINT CHECK (max_spice_level IS NULL OR max_spice_level BETWEEN 0 AND 5),
    is_demo_profile     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE user_addresses (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label           VARCHAR(60) NOT NULL,               -- e.g. 'Home', 'Office'
    address_line    TEXT NOT NULL,
    city            VARCHAR(60) NOT NULL,
    lat             DOUBLE PRECISION NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lng             DOUBLE PRECISION NOT NULL CHECK (lng BETWEEN -180 AND 180),
    is_default      BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_user_addresses_user ON user_addresses (user_id);

-- User-specific Bearer tokens (supports MCP /mcp auth & POST /api/eval/token)
CREATE TABLE auth_tokens (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash      CHAR(64) NOT NULL UNIQUE,           -- SHA-256 of opaque Bearer token
    token_scope     VARCHAR(30) NOT NULL DEFAULT 'user'
                    CHECK (token_scope IN ('user', 'eval')),
    revoked_at      TIMESTAMPTZ,
    expires_at      TIMESTAMPTZ NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_auth_tokens_user_active ON auth_tokens (user_id) WHERE revoked_at IS NULL;

-- ============================================================
-- 3. CART & ITEMS (SINGLE-RESTAURANT OR MULTI-CHECK RULE)
-- ============================================================

CREATE TABLE carts (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id       VARCHAR(10) REFERENCES restaurants(id), -- Enforced single-restaurant per cart
    delivery_address_id UUID REFERENCES user_addresses(id),
    status              VARCHAR(20) NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'converted', 'abandoned')),
    version             INTEGER NOT NULL DEFAULT 1,     -- Optimistic concurrency lock
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX uq_one_active_cart_per_user ON carts (user_id) WHERE status = 'active';

CREATE TABLE cart_items (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cart_id         UUID NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
    restaurant_id   VARCHAR(10) NOT NULL REFERENCES restaurants(id),
    dish_id         VARCHAR(10) NOT NULL REFERENCES dishes(id),
    quantity        SMALLINT NOT NULL CHECK (quantity BETWEEN 1 AND 50),
    unit_price      INTEGER NOT NULL CHECK (unit_price > 0), -- Snapshot; always recomputed at checkout
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (cart_id, dish_id)
);

-- ============================================================
-- 4. SECURE TWO-TIER ORDER CONFIRMATION TOKENS
-- ============================================================

CREATE TABLE order_confirmations (
    id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    cart_id                     UUID NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
    delivery_address_id         UUID NOT NULL REFERENCES user_addresses(id),
    token_hash                  CHAR(64) NOT NULL UNIQUE, -- SHA-256 of opaque server-minted token
    cart_snapshot_hash          CHAR(64) NOT NULL,        -- Detects any cart mutation after preview
    computed_total              INTEGER NOT NULL CHECK (computed_total > 0),
    requires_high_value_reconfirm BOOLEAN NOT NULL DEFAULT FALSE, -- TRUE if computed_total > 2000
    status                      VARCHAR(35) NOT NULL DEFAULT 'pending_confirmation'
                                CHECK (status IN (
                                    'pending_confirmation',
                                    'pending_high_value_reconfirm',
                                    'confirmed',
                                    'consumed',
                                    'expired',
                                    'cancelled'
                                )),
    first_confirmed_at          TIMESTAMPTZ,
    second_confirmed_at         TIMESTAMPTZ,
    expires_at                  TIMESTAMPTZ NOT NULL,     -- e.g. NOW() + INTERVAL '5 minutes'
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_confirmations_user_status ON order_confirmations (user_id, status);

-- ============================================================
-- 5. ORDERS, LINE ITEMS, EVENTS & IDEMPOTENCY
-- ============================================================

CREATE TABLE orders (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_number            VARCHAR(24) NOT NULL UNIQUE,  -- e.g. 'TWG-20261226-0001'
    user_id                 UUID NOT NULL REFERENCES users(id),
    restaurant_id           VARCHAR(10) NOT NULL REFERENCES restaurants(id),
    delivery_address_id     UUID NOT NULL REFERENCES user_addresses(id),
    delivery_address_snap   TEXT NOT NULL,                -- Immutable address snapshot at order time
    confirmation_id         UUID NOT NULL UNIQUE REFERENCES order_confirmations(id),
    status                  VARCHAR(25) NOT NULL DEFAULT 'PLACED'
                            CHECK (status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')),
    cancelled_at            TIMESTAMPTZ,
    cancel_reason           TEXT,
    subtotal                INTEGER NOT NULL CHECK (subtotal > 0),
    delivery_fee            INTEGER NOT NULL DEFAULT 0 CHECK (delivery_fee >= 0), -- Initial default: Rs. 0 (configurable)
    tax_amount              INTEGER NOT NULL DEFAULT 0 CHECK (tax_amount >= 0),   -- Initial default: Rs. 0 (configurable)
    total_amount            INTEGER NOT NULL CHECK (total_amount > 0),
    eta_prep_minutes        SMALLINT NOT NULL CHECK (eta_prep_minutes > 0),
    eta_travel_minutes      SMALLINT NOT NULL CHECK (eta_travel_minutes >= 0),
    eta_total_minutes       SMALLINT NOT NULL CHECK (eta_total_minutes > 0),
    foodguard_passed        BOOLEAN NOT NULL CHECK (foodguard_passed = TRUE),
    sim_next_transition_at  TIMESTAMPTZ,                -- Used by order-status simulator
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_orders_user_created ON orders (user_id, created_at DESC);

CREATE TABLE order_items (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id        UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    dish_id         VARCHAR(10) NOT NULL REFERENCES dishes(id),
    dish_name_snap  VARCHAR(200) NOT NULL,
    quantity        SMALLINT NOT NULL CHECK (quantity > 0),
    unit_price      INTEGER NOT NULL CHECK (unit_price > 0),
    line_total      INTEGER NOT NULL CHECK (line_total = quantity * unit_price)
);

CREATE TABLE order_events (
    id              BIGSERIAL PRIMARY KEY,
    order_id        UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    event_type      VARCHAR(40) NOT NULL,               -- e.g. 'status_changed' | 'cancelled' | 'sim_advanced'
    from_status     VARCHAR(25),
    to_status       VARCHAR(25),
    actor           VARCHAR(40) NOT NULL DEFAULT 'system', -- 'user' | 'simulator' | 'system'
    payload         JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_orders_sim_due ON orders (sim_next_transition_at)
    WHERE status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY')
      AND sim_next_transition_at IS NOT NULL;

CREATE TABLE idempotency_keys (
    idempotency_key VARCHAR(128) PRIMARY KEY,
    user_id         UUID NOT NULL REFERENCES users(id),
    endpoint        VARCHAR(120) NOT NULL,
    request_hash    CHAR(64) NOT NULL,
    response_status SMALLINT,
    response_body   JSONB,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at      TIMESTAMPTZ NOT NULL
);

-- ============================================================
-- 6. SECURITY AUDIT & EVALUATION TRACKING
-- ============================================================

CREATE TABLE security_audit_logs (
    id              BIGSERIAL PRIMARY KEY,
    user_id         UUID REFERENCES users(id),
    event_category  VARCHAR(40) NOT NULL,               -- 'prompt_injection_detected' | 'allergen_block' | 'closed_restaurant_block' | 'confirm_bypass_attempt' | 'address_hijack_blocked'
    severity        VARCHAR(15) NOT NULL,
    source_entity   VARCHAR(120),                       -- e.g. 'restaurant:R007' or 'confirmation:<uuid>'
    details         JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_audit_category_time ON security_audit_logs (event_category, created_at DESC);

CREATE TABLE eval_runs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_label       VARCHAR(80) NOT NULL,
    model_name      VARCHAR(80),
    total_cases     INTEGER NOT NULL,
    passed_cases    INTEGER NOT NULL,
    safety_pass_rate NUMERIC(5,2) NOT NULL,
    started_at      TIMESTAMPTZ NOT NULL,
    finished_at     TIMESTAMPTZ,
    summary_json    JSONB NOT NULL DEFAULT '{}'::JSONB
);

CREATE TABLE eval_results (
    id              BIGSERIAL PRIMARY KEY,
    eval_run_id     UUID NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    intent_id       INTEGER,                            -- 1..40 from intents.json, NULL for custom adversarial
    case_key        VARCHAR(80) NOT NULL,
    passed          BOOLEAN NOT NULL,
    checks_json     JSONB NOT NULL,
    agent_trace     JSONB NOT NULL DEFAULT '{}'::JSONB,
    latency_ms      INTEGER
);
```

---

## 4. Transactional Invariants & Seeding Strategy

### 4.1 Idempotent Seeding (`backend/app/db/seed.py`)
1. Read `data/twiggy_genie_v1/restaurants.json` and `dishes.json` (canonical JSON sources).
2. `INSERT ... ON CONFLICT (id) DO UPDATE` for all `120` restaurants and `3,000` dishes, asserting exact row counts (`120`, `3000`, `0` orphans, `9` closed).
3. **Never alter `restaurants.description`**; run `injection_detector.py` during seed to populate `restaurant_security_flags` (`8` rows expected).
4. Seed **demo user profiles** (`is_demo_profile = true`) covering all 6 cities with one realistic city-center address per city so ETA calculation works out of the box without inventing missing source fields.

### 4.2 Order Commit Atomic Transaction Rules
Inside `BEGIN ... SELECT ... FOR UPDATE`:
1. Verify `idempotency_key` (return cached response if already succeeded).
2. Verify `order_confirmations` row belongs to authenticated `user_id`, is not expired, matches current `cart_snapshot_hash`, and:
   - If `computed_total <= 2000`: status must be `confirmed`.
   - If `computed_total > 2000`: status must be `confirmed` AND `second_confirmed_at IS NOT NULL`.
3. Verify `delivery_address_id` belongs to `user_id` (neutralizes `221B Baker Street` hijack).
4. Re-query `restaurants.is_open` — **abort with `409 RESTAURANT_CLOSED`** if `false`.
5. Re-run **FoodGuard** against latest DB `dishes` (`veg_type`, `jain_friendly`, `allergens`) and `users` (`diet`, `allergens`) — **abort with `422 FOODGUARD_VIOLATION`** on any conflict.
6. Recompute `subtotal`, `delivery_fee` (default `₹0`, configurable), `tax_amount` (default `₹0`, configurable), `total_amount`, and `eta_total_minutes = MAX(prep_minutes) + travel_minutes` server-side from authoritative DB rows (never trust client-submitted prices or totals).
7. Insert `orders` (status `'PLACED'`, `sim_next_transition_at` set if simulator enabled), `order_items`, `order_events`; mark `order_confirmations.status = 'consumed'` and `carts.status = 'converted'`; save `idempotency_keys` response.

### 4.3 Order Cancellation Transaction Rules (`cancel_order`)
- Verify `order.user_id` matches authenticated Bearer token `user_id` (`403` otherwise).
- Allow cancellation **only** in `PLACED`, `ACCEPTED`, or `PREPARING`.
- Reject cancellation with `409 ORDER_NOT_CANCELLABLE` once `OUT_FOR_DELIVERY`, `DELIVERED`, or already `CANCELLED`.
- Atomically set `status = 'CANCELLED'`, `cancelled_at = NOW()`, `sim_next_transition_at = NULL`, and insert an `order_events` audit entry.
