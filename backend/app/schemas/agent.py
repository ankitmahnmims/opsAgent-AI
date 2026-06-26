from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class IntentType(str, Enum):
    ACCESS_REQUEST = "access_request"
    INCIDENT_REPORT = "incident_report"
    KUBERNETES_QUERY = "kubernetes_query"
    DEPLOYMENT_QUERY = "deployment_query"
    COST_QUERY = "cost_query"
    TERRAFORM_QUERY = "terraform_query"
    GENERAL = "general"
    UNKNOWN = "unknown"


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    session_id: str | None = None
    requester_email: str | None = None
    source: str = Field(default="api")


class ParsedIntent(BaseModel):
    intent_type: IntentType
    confidence: float = Field(..., ge=0.0, le=1.0)
    entities: dict[str, Any] = Field(default_factory=dict)
    routing_suggestion: str = "coordinator"
    requires_approval: bool = False
    is_actionable: bool = False
    summary: str = ""


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0


class ChatResponse(BaseModel):
    request_id: str
    session_id: str
    message: str
    parsed_intent: ParsedIntent
    token_usage: TokenUsage | None = None
