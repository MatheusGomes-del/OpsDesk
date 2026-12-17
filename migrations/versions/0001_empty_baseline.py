"""Establish the migration baseline before the first domain model.

Revision ID: 0001_empty_baseline
Revises:
"""

revision = "0001_empty_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """No application tables are defined in this delivery."""


def downgrade() -> None:
    """No application tables exist to remove."""
