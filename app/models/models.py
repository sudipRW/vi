"""
Phase 1 models — only what the lead capture loop needs.
Users, Companies, Investors, Deals, Leads, SavedSearches, ChatbotSessions.
"""
import uuid
from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.session import Base


class User(Base):
    """Paying subscriber — created only after conversion from lead."""
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(255))
    plan = Column(String(50), default="trial")        # trial | pro | enterprise
    role = Column(String(50), default="viewer")       # viewer | editor | admin
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    last_login = Column(DateTime(timezone=True))

    saved_searches = relationship("SavedSearch", back_populates="user")


class Investor(Base):
    __tablename__ = "investors"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(500), nullable=False, index=True)
    investor_type = Column(String(50))    # PE | VC | Angel | Family Office
    headquarters = Column(String(255))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Company(Base):
    __tablename__ = "companies"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(500), nullable=False, index=True)
    sector = Column(String(100), index=True)
    sub_sector = Column(String(100))
    city = Column(String(100))
    state = Column(String(100))
    country = Column(String(100), default="India")
    founded_year = Column(Integer)
    description = Column(Text)
    mca_cin = Column(String(50), index=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    deals = relationship("Deal", back_populates="company")


class Deal(Base):
    __tablename__ = "deals"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id = Column(UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False, index=True)
    deal_type = Column(String(50), index=True)    # PE | VC | M&A | IPO | Buyout | Exit
    deal_stage = Column(String(50), index=True)   # Seed | Series A-F | Growth | Pre-IPO
    amount_usd_mn = Column(Float)
    valuation_usd_mn = Column(Float)
    deal_date = Column(DateTime(timezone=True), index=True)
    sector = Column(String(100), index=True)
    geography = Column(String(100), index=True)
    summary = Column(Text)
    lead_investor_id = Column(UUID(as_uuid=True), ForeignKey("investors.id"))
    co_investors = Column(JSON, default=list)
    provenance = Column(String(50), default="editorial")   # editorial | mca | scraped
    editorial_verified = Column(Boolean, default=False)
    version = Column(Integer, default=1)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    company = relationship("Company", back_populates="deals")
    lead_investor = relationship("Investor")


class Lead(Base):
    """
    A prospect who completed the chatbot flow.
    access_tier is derived from LLM score and controls what data they can see.
    """
    __tablename__ = "leads"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), index=True)
    name = Column(String(255))
    organisation = Column(String(255))

    # Chatbot answers
    role = Column(String(50))        # PE | VC | IB | Advisor | Corporate | Academic
    sector = Column(String(100))
    use_case = Column(String(100))   # sourcing | due_diligence | benchmarking | research
    timeline = Column(String(100))   # ready_now | 1_3_months | exploring | approval_needed

    # LLM scoring output
    score = Column(String(20))                       # high | medium | low
    score_reasoning = Column(Text)
    demo_guide = Column(Text)                        # talking points for sales rep

    # Derived access tier — what data this lead can see
    access_tier = Column(String(20), default="blocked")  # trial | preview | blocked

    # CRM
    crm_contact_id = Column(String(255))
    demo_booked = Column(Boolean, default=False)
    demo_at = Column(DateTime(timezone=True))

    # Context
    original_query = Column(Text)    # the NLP query that triggered the chatbot
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SavedSearch(Base):
    """Only for converted subscribers (Phase 2 feature, table created now)."""
    __tablename__ = "saved_searches"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name = Column(String(255))
    query_text = Column(Text)
    structured_params = Column(JSON)
    alert_enabled = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="saved_searches")


class ChatbotSession(Base):
    """
    Tracks a single visitor's progress through the step-by-step chatbot flow.
    One session per browser visit. Steps are saved incrementally as the
    visitor answers each question so the conversation is resumable.

    Step progression per role:
      All roles   : identity → role → [branches below]
      IB/Law Firm : role → use_case → sector → deal_size → value_shown → converted
      PE/VC       : role → use_case → sector → value_shown → converted
      Entrepreneur: role → sector → open_criteria → value_shown → converted
      Education   : role → explore_area → value_shown → converted
    """
    __tablename__ = "chatbot_sessions"

    id            = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id    = Column(String(100), unique=True, index=True, nullable=False)

    # Identity (collected at Step 1)
    name          = Column(String(255))
    email         = Column(String(255), index=True)
    organisation  = Column(String(255))

    # Step tracker — where in the flow this visitor currently is
    current_step  = Column(String(50), default="identity")
    # Possible values:
    # identity | role | use_case | sector | deal_size | open_criteria |
    # explore_area | value_shown | converted

    # Collected answers (populated as steps complete)
    role          = Column(String(50))
    # PE Investor | VC Investor | Investment Banker | Law Firm |
    # Educational Institution | Entrepreneur | Others

    use_case      = Column(String(100))
    # Find comparable deals | Identify acquisition targets |
    # Track PE/VC activity | Explore the platform |
    # Deal sourcing | Due diligence | Benchmarking | Research

    sector        = Column(String(100))
    deal_size     = Column(String(50))
    # Below $10M | $10-50M | $50-100M | Above $100M

    open_criteria = Column(Text)   # free-text from open-ended questions
    explore_area  = Column(String(100))
    # Private company financials | PE/VC deals | M&A transactions | Investor profiles

    # Live data shown mid-conversation (the "instant value" card at Step 5)
    # Stored so the sales team knows what the visitor saw
    sample_data_shown = Column(JSON, default=dict)

    # Outcome tracking
    converted     = Column(Boolean, default=False)
    # True when visitor clicked "Start free trial" or "Book demo"

    conversion_action = Column(String(50))
    # trial | demo | exploring

    lead_id       = Column(UUID(as_uuid=True), ForeignKey("leads.id"), nullable=True)
    # Set when the session completes and a Lead record is created

    created_at    = Column(DateTime(timezone=True), server_default=func.now())
    updated_at    = Column(DateTime(timezone=True), onupdate=func.now())
