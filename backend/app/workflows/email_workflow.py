import re

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.email_agent import parse_email_intent
from app.services.audit_service import AuditService
from app.services.request_service import RequestService
from app.tools.gmail_tool import GmailTool

logger = structlog.get_logger()


def extract_email_address(from_header: str) -> str:
    """Pull bare email from 'First Last <email@domain.com>' format."""
    match = re.search(r"<([^>]+)>", from_header)
    return match.group(1) if match else from_header.strip()


def extract_first_name(from_header: str) -> str:
    """Extract first name from display name, fallback to 'there'."""
    name = re.sub(r"<[^>]+>", "", from_header).strip().strip('"')
    return name.split()[0] if name else "there"


def _build_reply_all_cc(email_data: dict, own_email: str) -> str | None:
    """
    Build the CC list for a reply-all.
    Includes original To + Cc fields, minus the ops inbox address itself.
    """
    all_recipients = []
    for field in ("to", "cc"):
        raw = email_data.get(field, "")
        if raw:
            all_recipients.extend([r.strip() for r in raw.split(",") if r.strip()])

    cc_list = [
        r for r in all_recipients
        if extract_email_address(r).lower() != own_email.lower()
    ]
    return ", ".join(cc_list) if cc_list else None


def _acknowledgment_body(
    first_name: str,
    request_ulid: str,
    summary: str,
    requires_approval: bool,
) -> str:
    if requires_approval:
        return f"""Hi {first_name},

Your request has been received and requires manager approval before it can be processed.

Request ID: {request_ulid}
Request Summary: {summary}
Status: Pending Approval

Manager: please reply "approve" to grant access or "deny" to reject this request.

--
OpsPilot AI | Platform Operations Assistant
"""
    return f"""Hi {first_name},

Your request has been received and is being processed.

Request ID: {request_ulid}
Request Summary: {summary}
Status: Received

You will receive a follow-up once it has been completed.

--
OpsPilot AI | Platform Operations Assistant
"""


class EmailWorkflow:
    def __init__(self, gmail_tool: GmailTool, own_email: str = "me"):
        self.gmail_tool = gmail_tool
        self.own_email = own_email

    async def process(self, email_data: dict, db: AsyncSession) -> bool:
        """Returns True if the email was actioned (reply sent), False if skipped."""
        sender_raw = email_data["from"]
        sender_email = extract_email_address(sender_raw)
        first_name = extract_first_name(sender_raw)
        subject = email_data["subject"]
        body = email_data["body"]
        message_id = email_data["message_id"]
        thread_id = email_data["thread_id"]
        internet_message_id = email_data.get("internet_message_id", "")

        logger.info(
            "email_processing_started",
            message_id=message_id,
            sender=sender_email,
            subject=subject,
        )

        # 1. Parse intent with Email Agent
        full_text = f"Subject: {subject}\n\n{body}"
        parsed_intent, token_usage = await parse_email_intent(
            sender=sender_raw,
            subject=subject,
            body=body,
        )

        # If parsing hard-errored (None), leave email unread — retry next poll
        if parsed_intent is None:
            logger.warning(
                "email_parse_error_will_retry",
                message_id=message_id,
                subject=subject,
            )
            return False

        # 2. Skip automated/non-actionable emails — mark as read and move on
        if not parsed_intent.is_actionable:
            logger.info(
                "email_skipped_not_actionable",
                sender=sender_email,
                subject=subject,
                intent_type=parsed_intent.intent_type,
            )
            try:
                await self.gmail_tool.mark_as_read(message_id)
            except Exception as e:
                logger.error("mark_as_read_failed", error=str(e), message_id=message_id)
            return False

        # 3. Build reply-all CC list (everyone on the original email except the ops inbox)
        cc = _build_reply_all_cc(email_data, self.own_email)

        # 4. Save request and audit log in a single DB transaction
        async with db.begin():
            request_svc = RequestService(db)
            audit_svc = AuditService(db)

            request = await request_svc.create(
                raw_message=full_text,
                source="email",
                parsed_intent=parsed_intent,
                requester_email=sender_email,
                extra_metadata={
                    "gmail_thread_id": thread_id,
                    "gmail_message_id": message_id,
                    "internet_message_id": internet_message_id,
                },
            )

            await request_svc.save_conversation(
                session_id=thread_id,
                role="user",
                content=full_text,
                request_id=request.id,
            )

            await request_svc.save_conversation(
                session_id=thread_id,
                role="assistant",
                content=parsed_intent.summary,
                request_id=request.id,
                token_usage=token_usage,
            )

            await audit_svc.log(
                action="email.received",
                actor_email=sender_email,
                request_id=request.id,
                entity_type="request",
                entity_id=request.ulid,
                new_state={
                    "status": "received",
                    "source": "email",
                    "intent_type": parsed_intent.intent_type.value,
                    "requires_approval": parsed_intent.requires_approval,
                },
                metadata={
                    "gmail_message_id": message_id,
                    "gmail_thread_id": thread_id,
                    "internet_message_id": internet_message_id,
                    "subject": subject,
                    "cc_recipients": cc,
                    "requester_email": sender_email,
                },
            )

        # 5. Reply-all with acknowledgment (outside transaction — DB already committed)
        try:
            ack_body = _acknowledgment_body(
                first_name=first_name,
                request_ulid=request.ulid,
                summary=parsed_intent.summary,
                requires_approval=parsed_intent.requires_approval,
            )
            await self.gmail_tool.send_reply(
                to=sender_email,
                subject=subject,
                body=ack_body,
                thread_id=thread_id,
                cc=cc,
                in_reply_to=internet_message_id or None,
            )
            logger.info("acknowledgment_sent", to=sender_email, cc=cc or "none")
        except Exception as e:
            logger.error("acknowledgment_send_failed", error=str(e), sender=sender_email)

        # 6. Mark as read so the poller skips it next cycle
        try:
            await self.gmail_tool.mark_as_read(message_id)
        except Exception as e:
            logger.error("mark_as_read_failed", error=str(e), message_id=message_id)

        logger.info(
            "email_processed",
            request_id=request.ulid,
            intent_type=parsed_intent.intent_type,
            sender=sender_email,
        )
        return True
