import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class Request(Base, TimestampMixin):
    __tablename__ = "requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ulid: Mapped[str] = mapped_column(String(26), unique=True, nullable=False, index=True)
    requester_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    request_type: Mapped[str] = mapped_column(String(100), nullable=False, default="unknown")
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="received")
    raw_message: Mapped[str] = mapped_column(Text, nullable=False)
    parsed_intent: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="api")
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSONB, nullable=True)

    requester = relationship("User", back_populates="requests", foreign_keys=[requester_id])
    approvals = relationship("Approval", back_populates="request")
    conversations = relationship("Conversation", back_populates="request")
    audit_logs = relationship("AuditLog", back_populates="request")
