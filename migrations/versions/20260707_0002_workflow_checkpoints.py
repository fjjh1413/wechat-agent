"""add workflow checkpoints

Revision ID: 20260707_0002
Revises: 20260707_0001
Create Date: 2026-07-07 00:02:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260707_0002"
down_revision: str | None = "20260707_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workflow_checkpoints",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "job_id",
            sa.String(length=36),
            sa.ForeignKey("jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=9), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("job_id", "step", name="uq_workflow_checkpoints_job_step"),
    )
    op.create_index("ix_workflow_checkpoints_job_id", "workflow_checkpoints", ["job_id"])
    op.create_index("ix_workflow_checkpoints_status", "workflow_checkpoints", ["status"])


def downgrade() -> None:
    op.drop_index("ix_workflow_checkpoints_status", table_name="workflow_checkpoints")
    op.drop_index("ix_workflow_checkpoints_job_id", table_name="workflow_checkpoints")
    op.drop_table("workflow_checkpoints")
