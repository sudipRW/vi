"""
NLP Service — two jobs:
1. Parse a free-text search query into structured params (for Elasticsearch)
2. Score a lead from chatbot answers (for tiered access decision)
"""
import json
import re
from typing import Any, Dict, Tuple

from app.core.config import settings
from app.schemas.schemas import StructuredSearchParams

# ── Prompt: query parsing ─────────────────────────────────────────────────────

PARSE_PROMPT = """You are a search query parser for Venture Intelligence, an Indian PE/VC deal platform.

Extract structured parameters from the user query as JSON only. No explanation, no markdown.

{
  "sector": ["list from: Tech, SaaS, FinTech, Healthcare, BFSI, Consumer, Real Estate, Logistics, EdTech, Manufacturing, Energy, Media"],
  "deal_type": ["list from: PE, VC, M&A, IPO, Buyout, Exit, PIPE"],
  "deal_stage": ["list from: Seed, Pre-Series A, Series A, Series B, Series C, Series D, Growth, Pre-IPO"],
  "geography": ["Indian states/cities or India"],
  "date_from": "ISO date or null",
  "date_to": "ISO date or null",
  "amount_min_usd_mn": number or null,
  "amount_max_usd_mn": number or null,
  "company_name": "if a specific company mentioned, else null",
  "investor_name": "if a specific investor/fund mentioned, else null",
  "keywords": ["any other relevant terms"],
  "entities_detected": {"companies": [], "investors": [], "sectors": [], "geographies": []},
  "confidence": 0.0 to 1.0
}

Current year: 2025. Query: """

# ── Prompt: lead scoring ──────────────────────────────────────────────────────

SCORE_PROMPT = """You are a lead scoring agent for Venture Intelligence, an Indian PE/VC data platform.

Score this prospect and return JSON only. No markdown.

{
  "score": "high" | "medium" | "low",
  "score_reasoning": "2 sentence explanation",
  "demo_guide": "3-5 bullet points for the VI sales rep: what to show first, which deal examples, pain point to probe, likely objection to handle"
}

Scoring rules:
- high   = PE/VC/IB + deal sourcing or due diligence + ready_now or 1_3_months
- medium = any professional role + clear use case + timeline within 3 months
- low    = academic / exploring / approval_needed with no clear urgency

Prospect:
"""


async def parse_nlp_query(
    raw_query: str,
) -> Tuple[StructuredSearchParams, Dict[str, Any], float]:
    raw = await _call_llm(PARSE_PROMPT + raw_query)
    data = _safe_parse(raw)
    params = StructuredSearchParams(
        sector=data.get("sector") or None,
        deal_type=data.get("deal_type") or None,
        deal_stage=data.get("deal_stage") or None,
        geography=data.get("geography") or None,
        date_from=data.get("date_from"),
        date_to=data.get("date_to"),
        amount_min_usd_mn=data.get("amount_min_usd_mn"),
        amount_max_usd_mn=data.get("amount_max_usd_mn"),
        company_name=data.get("company_name"),
        investor_name=data.get("investor_name"),
        keywords=data.get("keywords") or None,
    )
    return params, data.get("entities_detected", {}), float(data.get("confidence", 0.8))


async def score_lead(lead_data: dict) -> dict:
    raw = await _call_llm(SCORE_PROMPT + json.dumps(lead_data, default=str))
    return _safe_parse(raw)


# ── LLM dispatch ─────────────────────────────────────────────────────────────

async def _call_llm(prompt: str) -> str:
    if settings.LLM_PROVIDER == "anthropic":
        return await _anthropic(prompt)
    return await _openai(prompt)


async def _anthropic(prompt: str) -> str:
    import anthropic
    client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
    msg = await client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=600,
        messages=[{"role": "user", "content": prompt}],
    )
    return msg.content[0].text


async def _openai(prompt: str) -> str:
    import openai
    client = openai.AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
    resp = await client.chat.completions.create(
        model="gpt-4o",
        max_tokens=600,
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": prompt}],
    )
    return resp.choices[0].message.content


def _safe_parse(raw: str) -> dict:
    cleaned = re.sub(r"```(?:json)?|```", "", raw).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return {}
