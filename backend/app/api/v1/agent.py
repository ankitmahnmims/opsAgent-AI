import uuid

import structlog
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.coordinator import parse_intent
from app.core.dependencies import get_db
from app.schemas.agent import ChatRequest, ChatResponse
from app.services.audit_service import AuditService
from app.services.request_service import RequestService

router = APIRouter()
logger = structlog.get_logger()


@router.post("/chat", response_model=ChatResponse)
async def chat(payload: ChatRequest, db: AsyncSession = Depends(get_db)):
    session_id = payload.session_id or str(uuid.uuid4())

    async with db.begin():
        request_svc = RequestService(db)
        audit_svc = AuditService(db)

        # 1. Save the incoming user message
        await request_svc.save_conversation(
            session_id=session_id,
            role="user",
            content=payload.message,
        )

        # 2. Ask Gemini to parse intent
        parsed_intent, token_usage = await parse_intent(
            message=payload.message,
            source=payload.source,
            requester_email=payload.requester_email or "unknown",
        )

        # 3. Persist the request record
        request = await request_svc.create(
            raw_message=payload.message,
            source=payload.source,
            parsed_intent=parsed_intent,
            requester_email=payload.requester_email,
        )

        # 4. Save the assistant's response with token usage (cost tracking)
        await request_svc.save_conversation(
            session_id=session_id,
            role="assistant",
            content=parsed_intent.summary,
            request_id=request.id,
            token_usage=token_usage,
        )

        # 5. Write audit log
        await audit_svc.log(
            action="request.received",
            actor_email=payload.requester_email,
            request_id=request.id,
            entity_type="request",
            entity_id=request.ulid,
            new_state={
                "status": "received",
                "intent_type": parsed_intent.intent_type.value,
                "requires_approval": parsed_intent.requires_approval,
            },
        )

    return ChatResponse(
        request_id=request.ulid,
        session_id=session_id,
        message=parsed_intent.summary,
        parsed_intent=parsed_intent,
        token_usage=token_usage,
    )
