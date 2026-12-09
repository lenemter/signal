"""add_service_favorites_tables

Revision ID: b8c9d0e1f2a3
Revises: f497053be66f
Create Date: 2026-12-03 13:56:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b8c9d0e1f2a3'
down_revision: str | Sequence[str] | None = 'f497053be66f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'user_service_favorites',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('service', sa.String(length=50), nullable=False),
        sa.Column('service_id', sa.String(length=255), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('artist', sa.String(length=255), nullable=False),
        sa.Column('cover', sa.String(length=1000), nullable=True),
        sa.Column('duration', sa.Integer(), nullable=False),
        sa.Column('added_at', sa.String(length=64), nullable=True),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('unliked', sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'service', 'service_id', name='uq_user_service_favorites_track'),
    )
    op.create_index(op.f('ix_user_service_favorites_id'), 'user_service_favorites', ['id'], unique=False)
    op.create_index(op.f('ix_user_service_favorites_user_id'), 'user_service_favorites', ['user_id'], unique=False)
    op.create_index(op.f('ix_user_service_favorites_service'), 'user_service_favorites', ['service'], unique=False)
    op.create_index(op.f('ix_user_service_favorites_service_id'), 'user_service_favorites', ['service_id'], unique=False)

    op.create_table(
        'user_service_favorite_syncs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('service', sa.String(length=50), nullable=False),
        sa.Column('latest_added_at', sa.String(length=64), nullable=True),
        sa.Column('remote_total', sa.Integer(), nullable=True),
        sa.Column('synced_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'service', name='uq_user_service_favorite_sync'),
    )
    op.create_index(op.f('ix_user_service_favorite_syncs_id'), 'user_service_favorite_syncs', ['id'], unique=False)
    op.create_index(op.f('ix_user_service_favorite_syncs_user_id'), 'user_service_favorite_syncs', ['user_id'], unique=False)
    op.create_index(op.f('ix_user_service_favorite_syncs_service'), 'user_service_favorite_syncs', ['service'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_user_service_favorite_syncs_service'), table_name='user_service_favorite_syncs')
    op.drop_index(op.f('ix_user_service_favorite_syncs_user_id'), table_name='user_service_favorite_syncs')
    op.drop_index(op.f('ix_user_service_favorite_syncs_id'), table_name='user_service_favorite_syncs')
    op.drop_table('user_service_favorite_syncs')

    op.drop_index(op.f('ix_user_service_favorites_service_id'), table_name='user_service_favorites')
    op.drop_index(op.f('ix_user_service_favorites_service'), table_name='user_service_favorites')
    op.drop_index(op.f('ix_user_service_favorites_user_id'), table_name='user_service_favorites')
    op.drop_index(op.f('ix_user_service_favorites_id'), table_name='user_service_favorites')
    op.drop_table('user_service_favorites')
