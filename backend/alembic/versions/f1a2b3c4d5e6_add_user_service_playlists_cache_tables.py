"""add_user_service_playlists_cache_tables

Revision ID: f1a2b3c4d5e6
Revises: e7f8a9b0c1d2
Create Date: 2026-12-07 22:20:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1a2b3c4d5e6"
down_revision: str | Sequence[str] | None = "e7f8a9b0c1d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create user_service_playlists and user_service_playlist_syncs tables."""
    op.create_table(
        "user_service_playlists",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "service",
            sa.Enum(
                "youtube",
                "soundcloud",
                "spotify",
                "yandex",
                "vk",
                "local",
                name="service",
                native_enum=False,
                length=50,
            ),
            nullable=False,
        ),
        sa.Column("service_id", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("cover", sa.String(length=1000), nullable=True),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("owner_name", sa.String(length=255), nullable=True),
        sa.Column("tracks_count", sa.Integer(), nullable=True),
        sa.Column("external_url", sa.String(length=1000), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "service", "service_id", name="uq_user_service_playlist"
        ),
    )
    op.create_index(
        op.f("ix_user_service_playlists_id"),
        "user_service_playlists",
        ["id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_service_playlists_service"),
        "user_service_playlists",
        ["service"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_service_playlists_service_id"),
        "user_service_playlists",
        ["service_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_service_playlists_user_id"),
        "user_service_playlists",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "user_service_playlist_syncs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "service",
            sa.Enum(
                "youtube",
                "soundcloud",
                "spotify",
                "yandex",
                "vk",
                "local",
                name="service",
                native_enum=False,
                length=50,
            ),
            nullable=False,
        ),
        sa.Column(
            "synced_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "service", name="uq_user_service_playlist_sync"
        ),
    )
    op.create_index(
        op.f("ix_user_service_playlist_syncs_id"),
        "user_service_playlist_syncs",
        ["id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_service_playlist_syncs_service"),
        "user_service_playlist_syncs",
        ["service"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_service_playlist_syncs_user_id"),
        "user_service_playlist_syncs",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop user_service_playlists and user_service_playlist_syncs tables."""
    op.drop_index(
        op.f("ix_user_service_playlist_syncs_user_id"),
        table_name="user_service_playlist_syncs",
    )
    op.drop_index(
        op.f("ix_user_service_playlist_syncs_service"),
        table_name="user_service_playlist_syncs",
    )
    op.drop_index(
        op.f("ix_user_service_playlist_syncs_id"),
        table_name="user_service_playlist_syncs",
    )
    op.drop_table("user_service_playlist_syncs")

    op.drop_index(
        op.f("ix_user_service_playlists_user_id"),
        table_name="user_service_playlists",
    )
    op.drop_index(
        op.f("ix_user_service_playlists_service_id"),
        table_name="user_service_playlists",
    )
    op.drop_index(
        op.f("ix_user_service_playlists_service"),
        table_name="user_service_playlists",
    )
    op.drop_index(
        op.f("ix_user_service_playlists_id"),
        table_name="user_service_playlists",
    )
    op.drop_table("user_service_playlists")
