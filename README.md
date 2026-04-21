# Venture Intelligence — Phase 1 Backend

**Scope:** Lead capture loop only.
`Visitor → NLP search → Chatbot → Scored lead → Tiered data access → Demo booked`

---

## How access tiers work

Every search request is gated by a token decoded in `app/core/security.py:resolve_access_tier()`.

| Who                        | Token sent               | Tier      | Sees                                      |
|----------------------------|--------------------------|-----------|-------------------------------------------|
| Anonymous visitor          | None                     | `blocked` | 5 results, names + amounts hidden         |
| Low-score chatbot lead     | Lead JWT (tier=blocked)  | `blocked` | Same as anonymous                         |
| Medium-score chatbot lead  | Lead JWT (tier=preview)  | `preview` | 10 results, names visible, amounts hidden |
| High-score chatbot lead    | Lead JWT (tier=trial)    | `trial`   | 20 results, full data                     |
| Paid subscriber            | Subscriber JWT           | `full`    | Unlimited, full data                      |

The chatbot score → tier mapping is in `app/api/v1/routes/leads.py`:
```
high   → trial
medium → preview
low    → blocked
```

---

## Quick start

```powershell
# 1. Start Postgres, Redis, Elasticsearch
docker-compose up -d

# 2. Install dependencies (Python 3.11 or 3.12 required)
pip install -r requirements.txt

# 3. Set environment
copy .env.example .env   # add ANTHROPIC_API_KEY

# 4. Run migrations
$env:DATABASE_URL = "postgresql+asyncpg://vi:vi@localhost:5432/vi_db"
alembic upgrade head

# 5. Start API
uvicorn app.main:app --reload
# Docs: http://localhost:8000/docs
```

---

## The lead capture flow — step by step

### Mode 1: Claude AI widget (single-shot, from chatbot.html)
```
POST /api/v1/nlp/parse          ← parse query (no auth)
POST /api/v1/leads/capture      ← all 4 answers at once
← { access_token, access_tier, message, demo_url }
```

### Mode 2: Structured button-driven UI (step-by-step)
```
POST /api/v1/leads/session/start   ← widget opens, session_id from frontend
← { message: "Welcome...", next_step: "identity" }

POST /api/v1/leads/step  { session_id, step: "identity", answer: "Priya | priya@fund.com" }
← { next_step: "role", message: "Which best describes you?", buttons: [...] }

POST /api/v1/leads/step  { step: "role", answer: "Investment Banker" }
← { next_step: "use_case", buttons: ["Find comparable deals", ...] }

POST /api/v1/leads/step  { step: "use_case", answer: "Find comparable deals" }
← { next_step: "sector", buttons: ["IT/SaaS", "Healthcare", ...] }

POST /api/v1/leads/step  { step: "sector", answer: "Healthcare" }
← { next_step: "deal_size", buttons: ["Below $10M", "$10-50M", ...] }

POST /api/v1/leads/step  { step: "deal_size", answer: "$10-50M" }
← {
    next_step: "value_shown",
    message: "Here's a quick snapshot for Healthcare deals...",
    buttons: ["Start free trial", "Book a 10-min demo", "Continue exploring"],
    insight_card: {                     ← REAL DATA from Elasticsearch
      label: "Healthcare · $10–50M — snapshot",
      rows: [["Deals tracked", "47+"], ["Median round", "$22M"], ["Top investor", "ChrysCapital"]],
      tags: ["Healthcare", "$10–50M", "2024–2025"]
    }
  }

POST /api/v1/leads/step  { step: "value_shown", answer: "Book a 10-min demo" }
← {
    is_final: true,
    access_token: "eyJ...",    ← JWT with tier=trial stored by frontend
    access_tier: "trial",
    message: "Demo booked! Explore 20 deals while you wait..."
  }

All subsequent searches:
POST /api/v1/nlp/search  Authorization: Bearer <access_token>
← { tier: "trial", results: [...20 full deals], is_gated: true }
```

### Branching logic per role

| Role | Path |
|---|---|
| Investment Banker / Law Firm | role → use_case → sector → deal_size* → value_shown |
| PE Investor / VC Investor | role → use_case → sector → value_shown |
| Entrepreneur | role → sector → open_criteria → value_shown |
| Educational Institution | role → explore_area → value_shown |
| Others | role → use_case → sector → value_shown |

\* deal_size only added for "Find comparable deals" use case

---

## Files in this project

```
app/
├── main.py                          # App + 7 routers
├── core/
│   ├── config.py                    # All settings + TIER_CONFIG
│   └── security.py                  # JWT helpers + resolve_access_tier()
├── db/
│   ├── session.py                   # Lazy async Postgres engine
│   └── redis.py                     # Cache + rate limit counters
├── models/models.py                 # User, Company, Investor, Deal, Lead,
│                                    # SavedSearch, ChatbotSession
├── schemas/schemas.py               # All Pydantic request/response shapes
│                                    # incl. ChatbotStepRequest/Response, LeadBrief
├── services/
│   ├── chatbot_service.py           # Step branching logic + live data card builder
│   ├── nlp_service.py               # LLM: query parsing + lead scoring
│   └── search_service.py            # Elasticsearch + tier ceiling
├── api/v1/routes/
│   ├── nlp.py                       # POST /nlp/parse, POST /nlp/search
│   ├── leads.py                     # POST /leads/session/start ← chatbot opens
│   │                                # POST /leads/step          ← each button click
│   │                                # POST /leads/capture       ← AI widget (single-shot)
│   │                                # POST /leads/{id}/book-demo
│   ├── search.py                    # POST /search (structured, for API consumers)
│   ├── deals.py                     # GET /deals, GET /deals/{id}
│   ├── auth.py                      # POST /auth/login, /register, /refresh
│   ├── analytics.py                 # POST /analytics/events (funnel tracking)
│   └── admin.py                     # GET /admin/leads (pipeline)
│                                    # GET /admin/leads/{id}/brief (sales brief)
│                                    # GET /admin/leads/funnel (conversion stats)
│                                    # GET /admin/sessions (drop-off analysis)
│                                    # GET /admin/deals/unverified (editorial queue)
├── middleware/
│   ├── rate_limit.py                # Redis-backed, 3 tiers
│   └── logging.py                   # Structured JSON per request
└── workers/
    └── mca_ingestion.py             # MCA filing OCR → DB pipeline

alembic/
├── versions/0001_initial.py         # Users, Companies, Deals, Leads, SavedSearches
└── versions/0002_chatbot_sessions.py # ChatbotSessions table
tests/test_phase1.py                 # 45+ tests covering full loop + step branching
docker-compose.yml                   # Postgres + Redis + Elasticsearch
requirements.txt
.env.example
```

---

## What's NOT in Phase 1 (deferred)

- Kafka / Zookeeper — added in Phase 2 for deal alert fanout
- WebSocket notifications — email-only for Phase 1
- Churn prediction / XGBoost — needs subscriber data first
- Vector/semantic search — BM25 is sufficient for V1
- Webhooks — enterprise feature for later
- Team seats / SSO — needed once enterprise customers arrive
