"""harden_playlist_constraints

Revision ID: e7f8a9b0c1d2
Revises: 1109ce054052
Create Date: 2026-12-07 22:06:00.000000

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7f8a9b0c1d2"
down_revision: str | Sequence[str] | None = "1109ce054052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add unique constraint on (user_id, normalized_name) for user_playlists."""
    with op.batch_alter_table("user_playlists") as batch_op:
        batch_op.create_unique_constraint(
            "uq_user_playlist_name", ["user_id", "normalized_name"]
        )


def downgrade() -> None:
    """Remove unique constraint on (user_id, normalized_name) from user_playlists."""
    with op.batch_alter_table("user_playlists") as batch_op:
        batch_op.drop_constraint("uq_user_playlist_name", type_="unique")
