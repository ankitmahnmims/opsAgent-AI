import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.config import settings
from app.database.session import AsyncSessionLocal
from app.integrations.gmail_client import GmailAuthError, GmailClient
from app.tasks.email_poller import poll_once

router = APIRouter()
logger = structlog.get_logger()


class PollResponse(BaseModel):
    found: int
    actioned: int
    skipped: int
    message: str


@router.post("/poll", response_model=PollResponse)
async def trigger_poll():
    """
    Process all unread emails in the inbox right now.
    Call this manually or via GCP Cloud Scheduler on whatever cadence you need.
    """
    try:
        result = await poll_once()
        found = result["found"]
        actioned = result["actioned"]
        skipped = result["skipped"]

        if found == 0:
            msg = "No new emails found"
        else:
            msg = f"{found} email(s) found — {actioned} actioned, {skipped} skipped (automated/notifications)"

        return PollResponse(found=found, actioned=actioned, skipped=skipped, message=msg)
    except GmailAuthError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        logger.error("poll_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/status")
async def gmail_status():
    """Check Gmail connection and token status."""
    client = GmailClient(
        credentials_path=settings.GMAIL_CREDENTIALS_PATH,
        token_path=settings.GMAIL_TOKEN_PATH,
    )
    return {
        "token_exists": client.is_authenticated(),
        "mailbox": settings.GMAIL_MAILBOX,
        "trigger": "manual (POST /api/v1/gmail/poll) or GCP Cloud Scheduler",
    }
