"""Phase 1 initial schema

Revision ID: 0001_initial
Revises:
Create Date: 2025-01-01
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(255)),
        sa.Column("plan", sa.String(50), server_default="trial"),
        sa.Column("role", sa.String(50), server_default="viewer"),
        sa.Column("is_active", sa.Boolean(), server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("last_login", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_users_email", "users", ["email"])

    op.create_table("investors",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(500), nullable=False),
        sa.Column("investor_type", sa.String(50)),
        sa.Column("headquarters", sa.String(255)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_investors_name", "investors", ["name"])

    op.create_table("companies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(500), nullable=False),
        sa.Column("sector", sa.String(100)),
        sa.Column("sub_sector", sa.String(100)),
        sa.Column("city", sa.String(100)),
        sa.Column("state", sa.String(100)),
        sa.Column("country", sa.String(100), server_default="India"),
        sa.Column("founded_year", sa.Integer()),
        sa.Column("description", sa.Text()),
        sa.Column("mca_cin", sa.String(50)),
        sa.Column("is_active", sa.Boolean(), server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_companies_name",    "companies", ["name"])
    op.create_index("ix_companies_sector",  "companies", ["sector"])
    op.create_index("ix_companies_mca_cin", "companies", ["mca_cin"])

    op.create_table("deals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("deal_type", sa.String(50)),
        sa.Column("deal_stage", sa.String(50)),
        sa.Column("amount_usd_mn", sa.Float()),
        sa.Column("valuation_usd_mn", sa.Float()),
        sa.Column("deal_date", sa.DateTime(timezone=True)),
        sa.Column("sector", sa.String(100)),
        sa.Column("geography", sa.String(100)),
        sa.Column("summary", sa.Text()),
        sa.Column("lead_investor_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("investors.id")),
        sa.Column("co_investors", postgresql.JSON(), server_default="[]"),
        sa.Column("provenance", sa.String(50), server_default="editorial"),
        sa.Column("editorial_verified", sa.Boolean(), server_default="false"),
        sa.Column("version", sa.Integer(), server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_deals_company_id", "deals", ["company_id"])
    op.create_index("ix_deals_deal_type",  "deals", ["deal_type"])
    op.create_index("ix_deals_deal_date",  "deals", ["deal_date"])
    op.create_index("ix_deals_sector",     "deals", ["sector"])

    op.create_table("leads",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255)),
        sa.Column("name", sa.String(255)),
        sa.Column("organisation", sa.String(255)),
        sa.Column("role", sa.String(50)),
        sa.Column("sector", sa.String(100)),
        sa.Column("use_case", sa.String(100)),
        sa.Column("timeline", sa.String(100)),
        sa.Column("score", sa.String(20)),
        sa.Column("score_reasoning", sa.Text()),
        sa.Column("demo_guide", sa.Text()),
        sa.Column("access_tier", sa.String(20), server_default="blocked"),
        sa.Column("crm_contact_id", sa.String(255)),
        sa.Column("demo_booked", sa.Boolean(), server_default="false"),
        sa.Column("demo_at", sa.DateTime(timezone=True)),
        sa.Column("original_query", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_leads_email", "leads", ["email"])

    op.create_table("saved_searches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255)),
        sa.Column("query_text", sa.Text()),
        sa.Column("structured_params", postgresql.JSON()),
        sa.Column("alert_enabled", sa.Boolean(), server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_saved_searches_user_id", "saved_searches", ["user_id"])


def downgrade():
    for t in ["saved_searches", "leads", "deals", "companies", "investors", "users"]:
        op.drop_table(t)
