"""add_core_user_tables

Revision ID: c9d0e1f2a3b4
Revises: a1b2c3d4e5f6
Create Date: 2026-12-03 21:10:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c9d0e1f2a3b4"
down_revision: str | Sequence[str] | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_table(table_name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table_name)


def upgrade() -> None:
    """Create missing core user tables if they do not already exist."""
    if not _has_table("user_listening_history"):
        op.create_table(
            "user_listening_history",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("service", sa.String(length=50), nullable=False),
            sa.Column("service_id", sa.String(length=255), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("artist", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("cover", sa.String(length=1000), nullable=True),
            sa.Column("duration", sa.Integer(), nullable=False, server_default="0"),
            sa.Column(
                "played_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "service", "service_id", name="uq_user_listening_history_track"),
        )
        op.create_index(op.f("ix_user_listening_history_id"), "user_listening_history", ["id"], unique=False)
        op.create_index(op.f("ix_user_listening_history_user_id"), "user_listening_history", ["user_id"], unique=False)
        op.create_index(op.f("ix_user_listening_history_service"), "user_listening_history", ["service"], unique=False)
        op.create_index(
            op.f("ix_user_listening_history_service_id"), "user_listening_history", ["service_id"], unique=False
        )
        op.create_index(
            op.f("ix_user_listening_history_played_at"), "user_listening_history", ["played_at"], unique=False
        )

    if not _has_table("user_playlist_history"):
        op.create_table(
            "user_playlist_history",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("playlist_key", sa.String(length=255), nullable=False),
            sa.Column(
                "played_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "playlist_key", name="uq_user_playlist_history_key"),
        )
        op.create_index(op.f("ix_user_playlist_history_id"), "user_playlist_history", ["id"], unique=False)
        op.create_index(op.f("ix_user_playlist_history_user_id"), "user_playlist_history", ["user_id"], unique=False)
        op.create_index(
            op.f("ix_user_playlist_history_playlist_key"), "user_playlist_history", ["playlist_key"], unique=False
        )
        op.create_index(
            op.f("ix_user_playlist_history_played_at"), "user_playlist_history", ["played_at"], unique=False
        )

    if not _has_table("user_likes"):
        op.create_table(
            "user_likes",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("service", sa.String(length=50), nullable=False),
            sa.Column("service_id", sa.String(length=255), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("artist", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("cover", sa.String(length=1000), nullable=True),
            sa.Column("duration", sa.Integer(), nullable=False, server_default="0"),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "service", "service_id", name="uq_user_likes_track"),
        )
        op.create_index(op.f("ix_user_likes_id"), "user_likes", ["id"], unique=False)
        op.create_index(op.f("ix_user_likes_user_id"), "user_likes", ["user_id"], unique=False)
        op.create_index(op.f("ix_user_likes_service"), "user_likes", ["service"], unique=False)
        op.create_index(op.f("ix_user_likes_service_id"), "user_likes", ["service_id"], unique=False)

    if not _has_table("user_playlists"):
        op.create_table(
            "user_playlists",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("normalized_name", sa.String(length=255), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_user_playlists_id"), "user_playlists", ["id"], unique=False)
        op.create_index(op.f("ix_user_playlists_user_id"), "user_playlists", ["user_id"], unique=False)
        op.create_index(op.f("ix_user_playlists_normalized_name"), "user_playlists", ["normalized_name"], unique=False)

    if not _has_table("user_playlist_tracks"):
        op.create_table(
            "user_playlist_tracks",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("playlist_id", sa.Integer(), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("service", sa.String(length=50), nullable=False),
            sa.Column("service_id", sa.String(length=255), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("artist", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("cover", sa.String(length=1000), nullable=True),
            sa.Column("duration", sa.Integer(), nullable=False, server_default="0"),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["playlist_id"], ["user_playlists.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("playlist_id", "service", "service_id", name="uq_user_playlist_tracks_item"),
        )
        op.create_index(op.f("ix_user_playlist_tracks_id"), "user_playlist_tracks", ["id"], unique=False)
        op.create_index(
            op.f("ix_user_playlist_tracks_playlist_id"), "user_playlist_tracks", ["playlist_id"], unique=False
        )
        op.create_index(op.f("ix_user_playlist_tracks_service"), "user_playlist_tracks", ["service"], unique=False)
        op.create_index(op.f("ix_user_playlist_tracks_service_id"), "user_playlist_tracks", ["service_id"], unique=False)

    if not _has_table("hidden_service_playlists"):
        op.create_table(
            "hidden_service_playlists",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("service", sa.String(length=50), nullable=False),
            sa.Column("service_id", sa.String(length=255), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "service", "service_id", name="uq_hidden_service_playlist"),
        )
        op.create_index(op.f("ix_hidden_service_playlists_id"), "hidden_service_playlists", ["id"], unique=False)
        op.create_index(
            op.f("ix_hidden_service_playlists_user_id"), "hidden_service_playlists", ["user_id"], unique=False
        )
        op.create_index(
            op.f("ix_hidden_service_playlists_service"), "hidden_service_playlists", ["service"], unique=False
        )
        op.create_index(
            op.f("ix_hidden_service_playlists_service_id"), "hidden_service_playlists", ["service_id"], unique=False
        )

    if not _has_table("user_service_accounts"):
        op.create_table(
            "user_service_accounts",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("service", sa.String(length=50), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("token", sa.String(), nullable=True),
            sa.Column("refresh_token", sa.String(), nullable=True),
            sa.Column("extra_data", sa.String(), nullable=True),
            sa.Column("account_name", sa.String(), nullable=True),
            sa.Column("account_id", sa.String(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "service", name="uq_user_service"),
        )
        op.create_index(op.f("ix_user_service_accounts_id"), "user_service_accounts", ["id"], unique=False)
        op.create_index(op.f("ix_user_service_accounts_user_id"), "user_service_accounts", ["user_id"], unique=False)
        op.create_index(op.f("ix_user_service_accounts_service"), "user_service_accounts", ["service"], unique=False)

    if not _has_table("user_track_trims"):
        op.create_table(
            "user_track_trims",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("service", sa.String(length=50), nullable=False),
            sa.Column("service_id", sa.String(length=255), nullable=False),
            sa.Column("start_seconds", sa.Float(), nullable=False),
            sa.Column("end_seconds", sa.Float(), nullable=False),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "service", "service_id", name="uq_user_track_trim"),
        )
        op.create_index(op.f("ix_user_track_trims_id"), "user_track_trims", ["id"], unique=False)
        op.create_index(op.f("ix_user_track_trims_user_id"), "user_track_trims", ["user_id"], unique=False)
        op.create_index(op.f("ix_user_track_trims_service"), "user_track_trims", ["service"], unique=False)
        op.create_index(op.f("ix_user_track_trims_service_id"), "user_track_trims", ["service_id"], unique=False)

    if not _has_table("user_uploads"):
        op.create_table(
            "user_uploads",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("original_name", sa.String(length=255), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("artist", sa.String(length=255), nullable=False, server_default="Моя музыка"),
            sa.Column("file_type", sa.String(length=20), nullable=False, server_default="MP3"),
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("duration_seconds", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("cover_file", sa.String(length=255), nullable=True),
            sa.Column("cover_template", sa.String(length=100), nullable=True),
            sa.Column("is_edited", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_user_uploads_id"), "user_uploads", ["id"], unique=False)
        op.create_index(op.f("ix_user_uploads_user_id"), "user_uploads", ["user_id"], unique=False)


def downgrade() -> None:
    """Drop core user tables created by this migration."""
    for table_name in (
        "user_uploads",
        "user_track_trims",
        "user_service_accounts",
        "hidden_service_playlists",
        "user_playlist_tracks",
        "user_playlists",
        "user_likes",
        "user_playlist_history",
        "user_listening_history",
    ):
        if _has_table(table_name):
            op.drop_table(table_name)
