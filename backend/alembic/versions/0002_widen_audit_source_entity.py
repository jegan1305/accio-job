"""Widen security_audit_logs.source_entity to accommodate UUID entity refs.

Revision ID: 0002_widen_audit_source_entity
Revises: 0001_initial_schema
Create Date: 2026-12-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_widen_audit_source_entity"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "security_audit_logs",
        "source_entity",
        existing_type=sa.String(length=40),
        type_=sa.String(length=120),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "security_audit_logs",
        "source_entity",
        existing_type=sa.String(length=120),
        type_=sa.String(length=40),
        existing_nullable=True,
    )
