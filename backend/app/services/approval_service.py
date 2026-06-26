import uuid
from datetime import datetime, timezone

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.approval import Approval

logger = structlog.get_logger()


class ApprovalService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self,
        request_id: uuid.UUID,
        decision: str,
        approver_id: uuid.UUID | None = None,
        comment: str | None = None,
    ) -> Approval:
        approval = Approval(
            request_id=request_id,
            approver_id=approver_id,
            decision=decision,
            comment=comment,
            decided_at=datetime.now(timezone.utc),
        )
        self.db.add(approval)
        await self.db.flush()
        logger.info("approval_recorded", request_id=str(request_id), decision=decision)
        return approval
