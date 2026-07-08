"""add quality reports and article review records

Revision ID: 20260708_0003
Revises: 20260707_0002
Create Date: 2026-07-08 00:03:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260708_0003"
down_revision: str | None = "20260707_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("jobs", "status", existing_type=sa.String(length=11), type_=sa.String(14))

    op.create_table(
        "article_quality_reports",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "article_id",
            sa.String(length=36),
            sa.ForeignKey("articles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("checker_name", sa.String(length=80), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("severity", sa.String(length=8), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_article_quality_reports_article_id",
        "article_quality_reports",
        ["article_id"],
    )
    op.create_index(
        "ix_article_quality_reports_checker_name",
        "article_quality_reports",
        ["checker_name"],
    )
    op.create_index("ix_article_quality_reports_severity", "article_quality_reports", ["severity"])

    op.create_table(
        "article_reviews",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "article_id",
            sa.String(length=36),
            sa.ForeignKey("articles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("action", sa.String(length=7), nullable=False),
        sa.Column("reviewer", sa.String(length=160), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_article_reviews_action", "article_reviews", ["action"])
    op.create_index("ix_article_reviews_article_id", "article_reviews", ["article_id"])
    op.create_index("ix_article_reviews_content_hash", "article_reviews", ["content_hash"])


def downgrade() -> None:
    op.drop_index("ix_article_reviews_content_hash", table_name="article_reviews")
    op.drop_index("ix_article_reviews_article_id", table_name="article_reviews")
    op.drop_index("ix_article_reviews_action", table_name="article_reviews")
    op.drop_table("article_reviews")

    op.drop_index("ix_article_quality_reports_severity", table_name="article_quality_reports")
    op.drop_index(
        "ix_article_quality_reports_checker_name",
        table_name="article_quality_reports",
    )
    op.drop_index("ix_article_quality_reports_article_id", table_name="article_quality_reports")
    op.drop_table("article_quality_reports")

    op.alter_column("jobs", "status", existing_type=sa.String(length=14), type_=sa.String(11))
