import uuid

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog

logger = structlog.get_logger()


class AuditService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def log(
        self,
        action: str,
        actor_email: str | None = None,
        request_id: uuid.UUID | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
        old_state: dict | None = None,
        new_state: dict | None = None,
        metadata: dict | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            request_id=request_id,
            actor_email=actor_email,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            old_state=old_state,
            new_state=new_state,
            metadata_=metadata,
        )
        self.db.add(entry)
        await self.db.flush()

        logger.info(
            "audit_logged",
            action=action,
            actor=actor_email,
            entity_type=entity_type,
            entity_id=entity_id,
        )
        return entry
