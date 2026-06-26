import re

import structlog

from app.core.config import settings
from app.services.audit_service import AuditService
from app.services.request_service import RequestService as _RequestService

# Senders that are definitively automated — skip without calling Gemini
_AUTOMATED_PATTERNS = re.compile(
    r"(noreply|no-reply|no_reply|donotreply|do-not-reply"
    r"|alerts?@|notifications?@|mailer@|daemon@|postmaster@"
    r"|mongodb-atlas-alerts|firebase-noreply|github-noreply"
    r"|bounce|auto-confirm|automated)",
    re.IGNORECASE,
)


def _is_obvious_automated(from_header: str) -> bool:
    """Fast pre-filter: returns True for clearly automated senders, no Gemini call needed."""
    return bool(_AUTOMATED_PATTERNS.search(from_header))
from app.database.session import AsyncSessionLocal
from app.integrations.github_client import GitHubAuthError, GitHubClient
from app.integrations.gmail_client import GmailAuthError, GmailClient
from app.services.request_service import RequestService
from app.services.user_service import UserService
from app.tools.github_tool import GitHubTool
from app.tools.gmail_tool import GmailTool
from app.workflows.access_workflow import AccessWorkflow
from app.workflows.email_workflow import EmailWorkflow

logger = structlog.get_logger()


def _build_gmail_tool() -> GmailTool:
    client = GmailClient(
        credentials_path=settings.GMAIL_CREDENTIALS_PATH,
        token_path=settings.GMAIL_TOKEN_PATH,
    )
    return GmailTool(client)


def _build_github_tool() -> GitHubTool | None:
    if not settings.GITHUB_TOKEN:
        return None
    client = GitHubClient(token=settings.GITHUB_TOKEN, org_name=settings.GITHUB_ORG)
    return GitHubTool(client)


async def _handle_email(email_data: dict, gmail_tool: GmailTool, github_tool: GitHubTool | None) -> bool:
    """
    Routes each email to the right handler:
    - Obvious automated sender → mark as read, no Gemini call
    - Reply in a pending_approval thread → approval handler
    - New email → email workflow
    Returns True if actioned, False if skipped.
    """
    thread_id = email_data["thread_id"]
    sender_email = email_data.get("from", "")

    # Pre-filter: skip obvious automated emails without touching Gemini
    if _is_obvious_automated(sender_email):
        logger.info(
            "email_prefiltered_automated",
            sender=sender_email,
            subject=email_data.get("subject", ""),
        )
        try:
            await gmail_tool.mark_as_read(email_data["message_id"])
        except Exception:
            pass
        return False

    # --- Read phase: look up pending request and manager (read-only session) ---
    pending_request = None
    manager = None

    async with AsyncSessionLocal() as read_db:
        request_svc = RequestService(read_db)
        pending_request = await request_svc.get_pending_by_thread_id(thread_id)

        if pending_request:
            user_svc = UserService(read_db)
            is_mgr, manager = await user_svc.is_manager(_extract_email(sender_email))

            if not is_mgr:
                original_requester = (pending_request.metadata_ or {}).get("requester_email", "")
                sender_addr = _extract_email(sender_email)

                if sender_addr.lower() == original_requester.lower():
                    # Original requester sent a follow-up (e.g. corrected repo name)
                    # Cancel the stale pending request, then re-process as a new request
                    logger.info(
                        "requester_followup_in_pending_thread",
                        sender=sender_addr,
                        old_request_ulid=pending_request.ulid,
                    )
                    await _cancel_request(
                        pending_request, actor_email=sender_addr, reason="requester_sent_followup"
                    )
                    pending_request = None  # reset so we route to email workflow below
                else:
                    # Unrelated third party — ignore
                    logger.info(
                        "third_party_reply_in_pending_thread",
                        sender=sender_email,
                        request_id=str(pending_request.id),
                    )
                    try:
                        await gmail_tool.mark_as_read(email_data["message_id"])
                    except Exception:
                        pass
                    return False

            if github_tool is None:
                logger.error("github_tool_not_configured_for_approval")
                return False
    # read_db closed — no transaction conflicts below

    # --- Write phase: fresh session for each handler ---
    if pending_request and manager:
        access_workflow = AccessWorkflow(github_tool=github_tool, gmail_tool=gmail_tool)
        await access_workflow.handle_approval_reply(
            email_data=email_data,
            pending_request=pending_request,
            manager=manager,
        )
        await gmail_tool.mark_as_read(email_data["message_id"])
        return True

    # Not a reply to a pending request — treat as new email
    email_workflow = EmailWorkflow(gmail_tool=gmail_tool, own_email=settings.GMAIL_MAILBOX)
    async with AsyncSessionLocal() as write_db:
        return await email_workflow.process(email_data, write_db)


def _extract_email(from_header: str) -> str:
    match = re.search(r"<([^>]+)>", from_header)
    return match.group(1) if match else from_header.strip()


async def _cancel_request(pending_request, actor_email: str, reason: str) -> None:
    """Cancel a pending_approval request and write an audit log entry."""
    async with AsyncSessionLocal() as db:
        async with db.begin():
            await _RequestService(db).update_status(pending_request.id, "cancelled")
            await AuditService(db).log(
                action="request.cancelled",
                actor_email=actor_email,
                request_id=pending_request.id,
                entity_type="request",
                entity_id=pending_request.ulid,
                old_state={"status": "pending_approval"},
                new_state={"status": "cancelled"},
                metadata={"reason": reason},
            )
    logger.info(
        "request_auto_cancelled",
        ulid=pending_request.ulid,
        reason=reason,
        actor=actor_email,
    )


async def poll_once(
    gmail_tool: GmailTool | None = None,
    github_tool: GitHubTool | None = None,
) -> dict:
    """
    Fetch and process unread emails.
    Returns breakdown: found, actioned, skipped.
    """
    if gmail_tool is None:
        gmail_tool = _build_gmail_tool()
    if github_tool is None:
        github_tool = _build_github_tool()

    emails = await gmail_tool.get_unread_emails(
        max_results=20,
        newer_than_days=settings.GMAIL_FETCH_DAYS,
    )

    if not emails:
        return {"found": 0, "actioned": 0, "skipped": 0}

    logger.info("emails_found", count=len(emails))

    actioned = 0
    skipped = 0
    for email_data in emails:
        try:
            was_actioned = await _handle_email(email_data, gmail_tool, github_tool)
            if was_actioned:
                actioned += 1
            else:
                skipped += 1
        except Exception as e:
            logger.error(
                "email_handling_failed",
                message_id=email_data.get("message_id"),
                subject=email_data.get("subject"),
                error=str(e),
            )

    return {"found": len(emails), "actioned": actioned, "skipped": skipped}
