"""add_recommendation_tables

Revision ID: a1b2c3d4e5f6
Revises: b8c9d0e1f2a3
Create Date: 2026-12-02 20:23:30.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "b8c9d0e1f2a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create user_track_signals and user_wave_cache tables."""
    op.create_table(
        "user_track_signals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("service", sa.String(length=50), nullable=False),
        sa.Column("service_id", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("artist", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("play_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("complete_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skip_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_listened_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("disliked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "last_event_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "service", "service_id", name="uq_user_track_signals_track"),
    )
    op.create_index("ix_user_track_signals_user_id", "user_track_signals", ["user_id"])
    op.create_index("ix_user_track_signals_service", "user_track_signals", ["service"])
    op.create_index("ix_user_track_signals_service_id", "user_track_signals", ["service_id"])
    op.create_index("ix_user_track_signals_disliked", "user_track_signals", ["disliked"])
    op.create_index("ix_user_track_signals_last_event_at", "user_track_signals", ["last_event_at"])

    op.create_table(
        "user_wave_cache",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("wave_date", sa.String(length=16), nullable=False),
        sa.Column("seed", sa.String(length=64), nullable=False),
        sa.Column("tracks_json", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_user_wave_cache_user"),
    )
    op.create_index("ix_user_wave_cache_user_id", "user_wave_cache", ["user_id"])


def downgrade() -> None:
    """Drop user_wave_cache and user_track_signals tables."""
    op.drop_table("user_wave_cache")
    op.drop_table("user_track_signals")
