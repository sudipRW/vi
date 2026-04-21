"""Add chatbot_sessions table

Revision ID: 0002_chatbot_sessions
Revises: 0001_initial
Create Date: 2025-01-02
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_chatbot_sessions"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "chatbot_sessions",
        sa.Column("id",           postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("session_id",   sa.String(100), nullable=False, unique=True),

        # Identity
        sa.Column("name",         sa.String(255)),
        sa.Column("email",        sa.String(255)),
        sa.Column("organisation", sa.String(255)),

        # Step tracking
        sa.Column("current_step", sa.String(50), server_default="identity"),

        # Collected answers
        sa.Column("role",         sa.String(50)),
        sa.Column("use_case",     sa.String(100)),
        sa.Column("sector",       sa.String(100)),
        sa.Column("deal_size",    sa.String(50)),
        sa.Column("open_criteria",sa.Text()),
        sa.Column("explore_area", sa.String(100)),

        # Live data shown
        sa.Column("sample_data_shown", postgresql.JSON(), server_default="{}"),

        # Outcome
        sa.Column("converted",         sa.Boolean(), server_default="false"),
        sa.Column("conversion_action", sa.String(50)),
        sa.Column("lead_id",           postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("leads.id"), nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_chatbot_sessions_session_id", "chatbot_sessions", ["session_id"])
    op.create_index("ix_chatbot_sessions_email",      "chatbot_sessions", ["email"])


def downgrade():
    op.drop_table("chatbot_sessions")
