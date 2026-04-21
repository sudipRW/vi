"""
MCA Filing Ingestion Worker
----------------------------
Polls S3/SQS for new Ministry of Corporate Affairs PDF filings,
OCRs them, extracts deal data via LLM, validates, deduplicates,
and writes to Postgres.

Run: python -m app.workers.mca_ingestion
"""
import asyncio
import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

log = logging.getLogger("vi.mca")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s — %(message)s")

CIN_RE = re.compile(r"^[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{2}\d{6}$")

EXTRACT_PROMPT = """Extract deal data from this MCA filing as JSON only. No markdown.
{
  "company_name": "string or null",
  "cin": "Corporate Identity Number or null",
  "deal_type": "PE | VC | M&A | Rights Issue | Preferential Allotment | Buyback or null",
  "amount_inr_cr": number or null,
  "amount_usd_mn": number or null,
  "deal_date": "ISO date or null",
  "investors": ["investor names"],
  "city": "string or null",
  "state": "string or null",
  "sector": "string or null",
  "notes": "any key qualitative details"
}
Filing text:
"""


# ── OCR ───────────────────────────────────────────────────────────────────────

async def extract_text_from_pdf(s3_key: str) -> str:
    from app.core.config import settings
    try:
        import boto3
        textract = boto3.client("textract", region_name=settings.AWS_REGION if hasattr(settings, "AWS_REGION") else "ap-south-1")
        response = textract.detect_document_text(
            Document={"S3Object": {"Bucket": getattr(settings, "S3_BUCKET", "vi-filings"), "Name": s3_key}}
        )
        return "\n".join(
            b["Text"] for b in response["Blocks"] if b["BlockType"] == "LINE"
        )
    except Exception as exc:
        log.warning(f"Textract failed ({exc}), trying pdfplumber")
        return await _pdfplumber_extract(s3_key)


async def _pdfplumber_extract(s3_key: str) -> str:
    import io
    import boto3
    import pdfplumber
    from app.core.config import settings
    s3 = boto3.client("s3")
    obj = s3.get_object(Bucket=getattr(settings, "S3_BUCKET", "vi-filings"), Key=s3_key)
    data = obj["Body"].read()
    pages = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            pages.append(page.extract_text() or "")
    return "\n".join(pages)


# ── LLM extraction ────────────────────────────────────────────────────────────

async def extract_deal_from_text(text: str) -> dict:
    from app.services.nlp_service import _call_llm, _safe_parse
    raw = await _call_llm(EXTRACT_PROMPT + text[:6000])
    return _safe_parse(raw)


# ── Validation ────────────────────────────────────────────────────────────────

def validate(record: dict) -> tuple[bool, list[str]]:
    errors = []
    if not record.get("company_name"):
        errors.append("Missing company_name")
    cin = record.get("cin", "")
    if cin and not CIN_RE.match(cin):
        errors.append(f"Invalid CIN: {cin}")
    if not record.get("deal_date"):
        errors.append("Missing deal_date")
    if not record.get("deal_type"):
        errors.append("Missing deal_type")
    return len(errors) == 0, errors


# ── Duplicate check ───────────────────────────────────────────────────────────

async def is_duplicate(cin: Optional[str], deal_date: Optional[str]) -> bool:
    if not cin or not deal_date:
        return False
    from app.db.session import get_session_factory
    from app.models.models import Company, Deal
    from sqlalchemy import select
    async with get_session_factory()() as db:
        company = await db.scalar(select(Company).where(Company.mca_cin == cin))
        if not company:
            return False
        try:
            date = datetime.fromisoformat(deal_date)
        except ValueError:
            return False
        existing = await db.scalar(
            select(Deal).where(Deal.company_id == company.id, Deal.deal_date == date)
        )
        return existing is not None


# ── Write to DB ───────────────────────────────────────────────────────────────

async def write_to_db(record: dict) -> Optional[str]:
    from app.db.session import get_session_factory
    from app.models.models import Company, Deal
    from sqlalchemy import select

    async with get_session_factory()() as db:
        # Upsert company
        cin = record.get("cin")
        company = None
        if cin:
            company = await db.scalar(select(Company).where(Company.mca_cin == cin))
        if not company:
            company = Company(
                name=record["company_name"],
                mca_cin=cin,
                city=record.get("city"),
                state=record.get("state"),
                sector=record.get("sector"),
                country="India",
            )
            db.add(company)
            await db.flush()

        # INR → USD conversion
        amount_usd_mn = record.get("amount_usd_mn")
        if not amount_usd_mn and record.get("amount_inr_cr"):
            amount_usd_mn = round(record["amount_inr_cr"] / 85, 2)

        deal = Deal(
            company_id=company.id,
            deal_type=record.get("deal_type", "PE"),
            amount_usd_mn=amount_usd_mn,
            deal_date=datetime.fromisoformat(record["deal_date"]) if record.get("deal_date") else datetime.now(timezone.utc),
            sector=record.get("sector") or company.sector,
            geography=record.get("state") or "India",
            summary=record.get("notes"),
            provenance="mca",
            editorial_verified=False,   # goes into editorial review queue
        )
        db.add(deal)
        await db.commit()
        await db.refresh(deal)
        log.info(f"Written deal {deal.id} for {company.name}")
        return str(deal.id)


# ── Full pipeline for one filing ──────────────────────────────────────────────

async def process_filing(s3_key: str) -> dict:
    log.info(f"Processing: {s3_key}")

    text = await extract_text_from_pdf(s3_key)
    if not text.strip():
        return {"status": "skipped", "reason": "empty_text", "s3_key": s3_key}

    record = await extract_deal_from_text(text)
    if not record.get("company_name"):
        return {"status": "failed", "reason": "extraction_failed", "s3_key": s3_key}

    valid, errors = validate(record)
    if not valid:
        return {"status": "invalid", "errors": errors, "s3_key": s3_key}

    if await is_duplicate(record.get("cin"), record.get("deal_date")):
        return {"status": "duplicate", "s3_key": s3_key}

    deal_id = await write_to_db(record)
    return {"status": "success", "deal_id": deal_id, "s3_key": s3_key}


# Alias used by the admin route
process_mca_filing = process_filing


# ── SQS polling loop ──────────────────────────────────────────────────────────

async def run():
    import boto3
    queue_url = os.environ.get("MCA_SQS_QUEUE_URL", "")
    if not queue_url:
        log.error("MCA_SQS_QUEUE_URL not set")
        return

    sqs = boto3.client("sqs", region_name=os.environ.get("AWS_REGION", "ap-south-1"))
    log.info(f"Polling SQS: {queue_url}")

    while True:
        resp = sqs.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=20)
        for msg in resp.get("Messages", []):
            body = json.loads(msg["Body"])
            result = await process_filing(body.get("s3_key", ""))
            log.info(result)
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=msg["ReceiptHandle"])
        await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(run())
