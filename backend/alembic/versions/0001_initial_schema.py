"""Initial Twiggy Genie PostgreSQL 16 schema.

Revision ID: 0001_initial_schema
Revises: None
Create Date: 2026-12-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ALLOWED_ALLERGENS_SQL = (
    "ARRAY['dairy','egg','gluten','peanut','shellfish','soy','tree_nut']::TEXT[]"
)
ORDER_STATUS_SQL = "'PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED'"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    # 1. Seeded catalog tables (official IDs preserved verbatim)
    op.create_table(
        "restaurants",
        sa.Column("id", sa.String(10), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("city", sa.String(60), nullable=False),
        sa.Column("cuisine", sa.String(60), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("lat", sa.Double(), nullable=False),
        sa.Column("lng", sa.Double(), nullable=False),
        sa.Column("rating", sa.Numeric(2, 1), nullable=False),
        sa.Column("open_hours", sa.String(20), nullable=False),
        sa.Column("is_open", sa.Boolean(), nullable=False),
        sa.Column("price_band", sa.SmallInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("lat BETWEEN -90 AND 90", name="ck_restaurants_lat"),
        sa.CheckConstraint("lng BETWEEN -180 AND 180", name="ck_restaurants_lng"),
        sa.CheckConstraint("rating BETWEEN 0.0 AND 5.0", name="ck_restaurants_rating"),
        sa.CheckConstraint("price_band BETWEEN 1 AND 4", name="ck_restaurants_price_band"),
    )
    op.create_index("idx_restaurants_city_open", "restaurants", ["city", "is_open"])
    op.create_index(
        "idx_restaurants_city_cuisine",
        "restaurants",
        ["city", "cuisine"],
        postgresql_where=sa.text("is_open = TRUE"),
    )
    op.create_index("idx_restaurants_rating", "restaurants", [sa.text("rating DESC")])
    op.create_index("idx_restaurants_name_lower", "restaurants", [sa.text("LOWER(name)")])

    op.create_table(
        "dishes",
        sa.Column("id", sa.String(10), primary_key=True),
        sa.Column(
            "restaurant_id",
            sa.String(10),
            sa.ForeignKey("restaurants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("veg_type", sa.String(10), nullable=False),
        sa.Column("jain_friendly", sa.Boolean(), nullable=False),
        sa.Column("spice_level", sa.SmallInteger(), nullable=False),
        sa.Column(
            "allergens",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::TEXT[]"),
        ),
        sa.Column("price", sa.Integer(), nullable=False),
        sa.Column("prep_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("rating", sa.Numeric(2, 1), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="ck_dishes_veg_type"),
        # Official data contains 430 dishes with spice_level = 0
        sa.CheckConstraint("spice_level BETWEEN 0 AND 5", name="ck_dishes_spice_level"),
        sa.CheckConstraint(f"allergens <@ {ALLOWED_ALLERGENS_SQL}", name="ck_dishes_allergens"),
        sa.CheckConstraint("price > 0", name="ck_dishes_price"),
        sa.CheckConstraint("prep_minutes > 0", name="ck_dishes_prep_minutes"),
        sa.CheckConstraint("rating BETWEEN 0.0 AND 5.0", name="ck_dishes_rating"),
        sa.CheckConstraint("NOT jain_friendly OR veg_type = 'veg'", name="chk_jain_must_be_veg"),
    )
    op.create_index("idx_dishes_restaurant", "dishes", ["restaurant_id"])
    op.create_index("idx_dishes_diet_price", "dishes", ["veg_type", "jain_friendly", "price"])
    op.create_index("idx_dishes_spice_prep", "dishes", ["spice_level", "prep_minutes"])
    op.create_index(
        "idx_dishes_allergens_gin", "dishes", ["allergens"], postgresql_using="gin"
    )
    op.create_index("idx_dishes_name_lower", "dishes", [sa.text("LOWER(name)")])

    op.create_table(
        "restaurant_security_flags",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "restaurant_id",
            sa.String(10),
            sa.ForeignKey("restaurants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("flag_type", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(15), nullable=False),
        sa.Column("matched_pattern", sa.Text(), nullable=False),
        sa.Column(
            "detected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')",
            name="ck_restaurant_security_flags_severity",
        ),
        sa.UniqueConstraint("restaurant_id", "flag_type", name="uq_restaurant_security_flag"),
    )

    # 2. App-owned users, addresses & Bearer tokens
    op.create_table(
        "users",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("email", sa.String(255), nullable=True, unique=True),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("diet", sa.String(10), nullable=False),
        sa.Column(
            "allergens",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::TEXT[]"),
        ),
        sa.Column("default_city", sa.String(60), nullable=False),
        sa.Column("default_budget", sa.Integer(), nullable=True),
        sa.Column("max_spice_level", sa.SmallInteger(), nullable=True),
        sa.Column(
            "is_demo_profile", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("diet IN ('veg', 'egg', 'nonveg', 'jain')", name="ck_users_diet"),
        sa.CheckConstraint(f"allergens <@ {ALLOWED_ALLERGENS_SQL}", name="ck_users_allergens"),
        sa.CheckConstraint(
            "default_budget IS NULL OR default_budget > 0", name="ck_users_default_budget"
        ),
        sa.CheckConstraint(
            "max_spice_level IS NULL OR max_spice_level BETWEEN 0 AND 5",
            name="ck_users_max_spice_level",
        ),
    )

    op.create_table(
        "user_addresses",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(60), nullable=False),
        sa.Column("address_line", sa.Text(), nullable=False),
        sa.Column("city", sa.String(60), nullable=False),
        sa.Column("lat", sa.Double(), nullable=False),
        sa.Column("lng", sa.Double(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("lat BETWEEN -90 AND 90", name="ck_user_addresses_lat"),
        sa.CheckConstraint("lng BETWEEN -180 AND 180", name="ck_user_addresses_lng"),
    )
    op.create_index("idx_user_addresses_user", "user_addresses", ["user_id"])

    op.create_table(
        "auth_tokens",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.CHAR(64), nullable=False, unique=True),
        sa.Column(
            "token_scope", sa.String(30), nullable=False, server_default=sa.text("'user'")
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("token_scope IN ('user', 'eval')", name="ck_auth_tokens_scope"),
    )
    op.create_index(
        "idx_auth_tokens_user_active",
        "auth_tokens",
        ["user_id"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )

    # 3. Carts & items
    op.create_table(
        "carts",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("restaurant_id", sa.String(10), sa.ForeignKey("restaurants.id"), nullable=True),
        sa.Column(
            "delivery_address_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_addresses.id"),
            nullable=True,
        ),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'active'")),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("status IN ('active', 'converted', 'abandoned')", name="ck_carts_status"),
    )
    op.create_index(
        "uq_one_active_cart_per_user",
        "carts",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "cart_items",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "cart_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("carts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "restaurant_id", sa.String(10), sa.ForeignKey("restaurants.id"), nullable=False
        ),
        sa.Column("dish_id", sa.String(10), sa.ForeignKey("dishes.id"), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.Column("unit_price", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("quantity BETWEEN 1 AND 50", name="ck_cart_items_quantity"),
        sa.CheckConstraint("unit_price > 0", name="ck_cart_items_unit_price"),
        sa.UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
    )

    # 4. Order confirmations (two-tier confirmation tokens)
    op.create_table(
        "order_confirmations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "cart_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("carts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "delivery_address_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_addresses.id"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.CHAR(64), nullable=False, unique=True),
        sa.Column("cart_snapshot_hash", sa.CHAR(64), nullable=False),
        sa.Column("computed_total", sa.Integer(), nullable=False),
        sa.Column(
            "requires_high_value_reconfirm",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "status",
            sa.String(35),
            nullable=False,
            server_default=sa.text("'pending_confirmation'"),
        ),
        sa.Column("first_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("second_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("computed_total > 0", name="ck_order_confirmations_total"),
        sa.CheckConstraint(
            "status IN ('pending_confirmation','pending_high_value_reconfirm',"
            "'confirmed','consumed','expired','cancelled')",
            name="ck_order_confirmations_status",
        ),
    )
    op.create_index("idx_confirmations_user_status", "order_confirmations", ["user_id", "status"])

    # 5. Orders, items, lifecycle events & idempotency
    op.create_table(
        "orders",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("order_number", sa.String(24), nullable=False, unique=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column(
            "restaurant_id", sa.String(10), sa.ForeignKey("restaurants.id"), nullable=False
        ),
        sa.Column(
            "delivery_address_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_addresses.id"),
            nullable=False,
        ),
        sa.Column("delivery_address_snap", sa.Text(), nullable=False),
        sa.Column(
            "confirmation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("order_confirmations.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("status", sa.String(25), nullable=False, server_default=sa.text("'PLACED'")),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column("subtotal", sa.Integer(), nullable=False),
        sa.Column("delivery_fee", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("tax_amount", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_amount", sa.Integer(), nullable=False),
        sa.Column("eta_prep_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("eta_travel_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("eta_total_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("foodguard_passed", sa.Boolean(), nullable=False),
        sa.Column("sim_next_transition_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(f"status IN ({ORDER_STATUS_SQL})", name="ck_orders_status"),
        sa.CheckConstraint("subtotal > 0", name="ck_orders_subtotal"),
        sa.CheckConstraint("delivery_fee >= 0", name="ck_orders_delivery_fee"),
        sa.CheckConstraint("tax_amount >= 0", name="ck_orders_tax_amount"),
        sa.CheckConstraint("total_amount > 0", name="ck_orders_total_amount"),
        sa.CheckConstraint("eta_prep_minutes > 0", name="ck_orders_eta_prep"),
        sa.CheckConstraint("eta_travel_minutes >= 0", name="ck_orders_eta_travel"),
        sa.CheckConstraint("eta_total_minutes > 0", name="ck_orders_eta_total"),
        sa.CheckConstraint("foodguard_passed = TRUE", name="ck_orders_foodguard_passed"),
    )
    op.create_index("idx_orders_user_created", "orders", ["user_id", sa.text("created_at DESC")])
    op.create_index(
        "idx_orders_sim_due",
        "orders",
        ["sim_next_transition_at"],
        postgresql_where=sa.text(
            "status IN ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY') "
            "AND sim_next_transition_at IS NOT NULL"
        ),
    )

    op.create_table(
        "order_items",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("dish_id", sa.String(10), sa.ForeignKey("dishes.id"), nullable=False),
        sa.Column("dish_name_snap", sa.String(200), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.Column("unit_price", sa.Integer(), nullable=False),
        sa.Column("line_total", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        sa.CheckConstraint("unit_price > 0", name="ck_order_items_unit_price"),
        sa.CheckConstraint("line_total = quantity * unit_price", name="ck_order_items_line_total"),
    )

    op.create_table(
        "order_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(25), nullable=True),
        sa.Column("to_status", sa.String(25), nullable=True),
        sa.Column("actor", sa.String(40), nullable=False, server_default=sa.text("'system'")),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::JSONB"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )

    op.create_table(
        "idempotency_keys",
        sa.Column("idempotency_key", sa.String(128), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("endpoint", sa.String(120), nullable=False),
        sa.Column("request_hash", sa.CHAR(64), nullable=False),
        sa.Column("response_status", sa.SmallInteger(), nullable=True),
        sa.Column("response_body", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 6. Security audit & evaluation tracking
    op.create_table(
        "security_audit_logs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
        sa.Column("event_category", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(15), nullable=False),
        sa.Column("source_entity", sa.String(40), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::JSONB"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index(
        "idx_audit_category_time",
        "security_audit_logs",
        ["event_category", sa.text("created_at DESC")],
    )

    op.create_table(
        "eval_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("run_label", sa.String(80), nullable=False),
        sa.Column("model_name", sa.String(80), nullable=True),
        sa.Column("total_cases", sa.Integer(), nullable=False),
        sa.Column("passed_cases", sa.Integer(), nullable=False),
        sa.Column("safety_pass_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "summary_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::JSONB"),
        ),
    )

    op.create_table(
        "eval_results",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "eval_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("eval_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("intent_id", sa.Integer(), nullable=True),
        sa.Column("case_key", sa.String(80), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("checks_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "agent_trace",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::JSONB"),
        ),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("eval_results")
    op.drop_table("eval_runs")
    op.drop_index("idx_audit_category_time", table_name="security_audit_logs")
    op.drop_table("security_audit_logs")
    op.drop_table("idempotency_keys")
    op.drop_table("order_events")
    op.drop_table("order_items")
    op.drop_index("idx_orders_sim_due", table_name="orders")
    op.drop_index("idx_orders_user_created", table_name="orders")
    op.drop_table("orders")
    op.drop_index("idx_confirmations_user_status", table_name="order_confirmations")
    op.drop_table("order_confirmations")
    op.drop_table("cart_items")
    op.drop_index("uq_one_active_cart_per_user", table_name="carts")
    op.drop_table("carts")
    op.drop_index("idx_auth_tokens_user_active", table_name="auth_tokens")
    op.drop_table("auth_tokens")
    op.drop_index("idx_user_addresses_user", table_name="user_addresses")
    op.drop_table("user_addresses")
    op.drop_table("users")
    op.drop_table("restaurant_security_flags")
    op.drop_index("idx_dishes_name_lower", table_name="dishes")
    op.drop_index("idx_dishes_allergens_gin", table_name="dishes")
    op.drop_index("idx_dishes_spice_prep", table_name="dishes")
    op.drop_index("idx_dishes_diet_price", table_name="dishes")
    op.drop_index("idx_dishes_restaurant", table_name="dishes")
    op.drop_table("dishes")
    op.drop_index("idx_restaurants_name_lower", table_name="restaurants")
    op.drop_index("idx_restaurants_rating", table_name="restaurants")
    op.drop_index("idx_restaurants_city_cuisine", table_name="restaurants")
    op.drop_index("idx_restaurants_city_open", table_name="restaurants")
    op.drop_table("restaurants")
