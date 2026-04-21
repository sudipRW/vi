"""
Search Service
Executes structured queries against Elasticsearch.
Applies the 4-tier access ceiling based on lead score.
"""
import json
from typing import Any, Dict, List, Optional, Tuple

from elasticsearch import AsyncElasticsearch

from app.core.config import settings, TIER_CONFIG
from app.db.redis import cache_get, cache_set
from app.schemas.schemas import DealResult, StructuredSearchParams

es = AsyncElasticsearch([settings.ES_URL])


async def search_deals(
    params: StructuredSearchParams,
    tier: str,
    page: int = 1,
    page_size: int = 20,
) -> Tuple[List[DealResult], Dict[str, Any], int]:
    """
    Execute search and apply access ceiling based on tier.
    Returns (results, aggregations, total_count).
    """
    cache_key = f"search:{tier}:{hash(str(params))}:{page}"
    cached = await cache_get(cache_key)
    if cached:
        data = json.loads(cached)
        return (
            [DealResult(**r) for r in data["results"]],
            data["aggs"],
            data["total"],
        )

    query = _build_query(params)
    offset = (page - 1) * page_size

    try:
        resp = await es.search(
            index=settings.ES_DEALS_INDEX,
            body={
                "query": query,
                "sort": [{"deal_date": {"order": "desc"}}],
                "from": offset,
                "size": page_size,
                "aggs": _aggregations(),
            },
        )
        total = resp["hits"]["total"]["value"]
        raw_hits = [h["_source"] for h in resp["hits"]["hits"]]
        aggs = _parse_aggs(resp.get("aggregations", {}))
    except Exception:
        # ES not available — return empty (dev mode)
        total, raw_hits, aggs = 0, [], {}

    results = _apply_tier_ceiling(raw_hits, tier)

    payload = {
        "results": [r.model_dump(mode="json") for r in results],
        "aggs": aggs,
        "total": total,
    }
    await cache_set(cache_key, json.dumps(payload), ttl=120)
    return results, aggs, total


def _apply_tier_ceiling(hits: List[dict], tier: str) -> List[DealResult]:
    """
    Apply the access ceiling defined in TIER_CONFIG.

    tier = "full"    → 100 results, name + amount visible
    tier = "trial"   → 20 results,  name + amount visible
    tier = "preview" → 10 results,  name visible, amount hidden
    tier = "blocked" → 5  results,  name + amount hidden
    """
    cfg = TIER_CONFIG.get(tier, TIER_CONFIG["blocked"])
    max_r = cfg["max_results"]
    show_name = cfg["show_name"]
    show_amount = cfg["show_amount"]

    results = []
    for i, hit in enumerate(hits):
        if i >= max_r:
            break  # hard cut — don't return beyond tier limit

        blurred = not show_name or not show_amount

        results.append(DealResult(
            id=str(hit.get("id", "")),
            deal_type=hit.get("deal_type"),
            deal_stage=hit.get("deal_stage"),
            deal_date=hit.get("deal_date"),
            sector=hit.get("sector"),
            geography=hit.get("geography"),
            company_name=hit.get("company_name", "") if show_name else "*** Subscribe to view",
            amount_usd_mn=hit.get("amount_usd_mn") if show_amount else None,
            valuation_usd_mn=hit.get("valuation_usd_mn") if show_amount else None,
            lead_investor=hit.get("lead_investor"),
            editorial_verified=hit.get("editorial_verified", False),
            blurred=blurred,
        ))
    return results


def _build_query(params: StructuredSearchParams) -> dict:
    must, filters = [], []

    if params.keywords:
        must.append({"multi_match": {
            "query": " ".join(params.keywords),
            "fields": ["company_name^3", "summary"],
        }})
    if params.company_name:
        must.append({"match": {"company_name": {"query": params.company_name, "fuzziness": "AUTO"}}})

    for field, values in [
        ("sector",    params.sector),
        ("deal_type", params.deal_type),
        ("deal_stage",params.deal_stage),
        ("geography", params.geography),
    ]:
        if values:
            filters.append({"terms": {field: values}})

    date_range = {}
    if params.date_from:
        date_range["gte"] = params.date_from.isoformat()
    if params.date_to:
        date_range["lte"] = params.date_to.isoformat()
    if date_range:
        filters.append({"range": {"deal_date": date_range}})

    if params.amount_min_usd_mn is not None or params.amount_max_usd_mn is not None:
        amt = {}
        if params.amount_min_usd_mn is not None:
            amt["gte"] = params.amount_min_usd_mn
        if params.amount_max_usd_mn is not None:
            amt["lte"] = params.amount_max_usd_mn
        filters.append({"range": {"amount_usd_mn": amt}})

    bool_q: Dict[str, Any] = {}
    if must:
        bool_q["must"] = must
    if filters:
        bool_q["filter"] = filters
    if not bool_q:
        bool_q["must"] = [{"match_all": {}}]

    return {"bool": bool_q}


def _aggregations() -> dict:
    return {
        "by_sector":    {"terms": {"field": "sector",    "size": 15}},
        "by_deal_type": {"terms": {"field": "deal_type", "size": 10}},
        "by_stage":     {"terms": {"field": "deal_stage","size": 10}},
        "total_funding":{"sum":   {"field": "amount_usd_mn"}},
        "avg_deal_size":{"avg":   {"field": "amount_usd_mn"}},
        "deals_per_quarter": {
            "date_histogram": {"field": "deal_date", "calendar_interval": "quarter"}
        },
    }


def _parse_aggs(raw: dict) -> dict:
    out = {}
    for key, agg in raw.items():
        if "buckets" in agg:
            out[key] = [{"key": b["key"], "count": b["doc_count"]} for b in agg["buckets"]]
        elif "value" in agg:
            out[key] = agg["value"]
    return out


async def index_deal(deal: dict) -> None:
    """Index or update a deal in Elasticsearch. Called by the MCA ingestion worker."""
    await es.index(index=settings.ES_DEALS_INDEX, id=str(deal["id"]), body=deal)
