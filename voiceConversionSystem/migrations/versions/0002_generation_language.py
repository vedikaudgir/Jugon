"""Store the selected XTTS language on generation jobs.

Revision ID: 0002_generation_language
Revises: 0001_initial
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_generation_language"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("generations", sa.Column("language", sa.String(length=8), nullable=True))


def downgrade() -> None:
    op.drop_column("generations", "language")
