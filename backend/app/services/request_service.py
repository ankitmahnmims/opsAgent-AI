import uuid

import structlog
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from ulid import ULID

from app.models.conversation import Conversation
from app.models.request import Request
from app.schemas.agent import ParsedIntent, TokenUsage

logger = structlog.get_logger()


class RequestService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self,
        raw_message: str,
        source: str = "api",
        parsed_intent: ParsedIntent | None = None,
        requester_email: str | None = None,
        status: str | None = None,
        extra_metadata: dict | None = None,
    ) -> Request:
        if status is None:
            status = (
                "pending_approval"
                if parsed_intent and parsed_intent.requires_approval
                else "received"
            )

        metadata: dict = {}
        if requester_email:
            metadata["requester_email"] = requester_email
        if extra_metadata:
            metadata.update(extra_metadata)

        request = Request(
            ulid=str(ULID()),
            raw_message=raw_message,
            source=source,
            request_type=parsed_intent.intent_type.value if parsed_intent else "unknown",
            status=status,
            parsed_intent=parsed_intent.model_dump() if parsed_intent else None,
            metadata_=metadata or None,
        )
        self.db.add(request)
        await self.db.flush()

        logger.info("request_created", request_id=str(request.id), ulid=request.ulid, status=status)
        return request

    async def save_conversation(
        self,
        session_id: str,
        role: str,
        content: str,
        request_id: uuid.UUID | None = None,
        token_usage: TokenUsage | None = None,
    ) -> Conversation:
        conv = Conversation(
            request_id=request_id,
            session_id=session_id,
            role=role,
            content=content,
            token_usage=token_usage.model_dump() if token_usage else None,
        )
        self.db.add(conv)
        await self.db.flush()
        return conv

    async def get_by_ulid(self, ulid: str) -> Request | None:
        result = await self.db.execute(select(Request).where(Request.ulid == ulid))
        return result.scalar_one_or_none()

    async def get_pending_by_thread_id(self, thread_id: str) -> Request | None:
        """Find a request that is awaiting approval and matches this Gmail thread."""
        result = await self.db.execute(
            select(Request).where(
                and_(
                    Request.metadata_["gmail_thread_id"].astext == thread_id,
                    Request.status == "pending_approval",
                )
            )
        )
        return result.scalar_one_or_none()

    async def update_status(self, request_id: uuid.UUID, status: str) -> None:
        result = await self.db.execute(select(Request).where(Request.id == request_id))
        request = result.scalar_one_or_none()
        if request:
            request.status = status
            await self.db.flush()
            logger.info("request_status_updated", request_id=str(request_id), status=status)
