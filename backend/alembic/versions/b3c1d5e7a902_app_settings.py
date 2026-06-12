"""app_settings table for dashboard-managed runtime settings

Revision ID: b3c1d5e7a902
Revises: 7ae2fb1f6665
Create Date: 2026-06-12

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b3c1d5e7a902'
down_revision: Union[str, None] = '7ae2fb1f6665'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'app_settings',
        sa.Column('key', sa.String(length=100), nullable=False),
        sa.Column('value', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.PrimaryKeyConstraint('key'),
        schema='pool',
    )


def downgrade() -> None:
    op.drop_table('app_settings', schema='pool')
