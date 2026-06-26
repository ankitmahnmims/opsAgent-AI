from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.schemas.agent import IntentType, ParsedIntent, TokenUsage


def _mock_intent(intent_type=IntentType.ACCESS_REQUEST):
    return ParsedIntent(
        intent_type=intent_type,
        confidence=0.95,
        entities={"repository": "payments-service", "role": "write"},
        routing_suggestion="access_agent",
        requires_approval=True,
        summary="John wants write access to payments-service repository.",
    )


def _mock_usage():
    return TokenUsage(input_tokens=450, output_tokens=120, total_tokens=570, cost_usd=0.0000698)


@pytest.mark.asyncio
async def test_chat_endpoint_parses_access_request(client):
    mock_intent = _mock_intent()
    mock_usage = _mock_usage()

    with patch("app.api.v1.agent.parse_intent", return_value=(mock_intent, mock_usage)), \
         patch("app.api.v1.agent.RequestService") as MockRequestSvc, \
         patch("app.api.v1.agent.AuditService") as MockAuditSvc:

        mock_request = MagicMock()
        mock_request.id = "00000000-0000-0000-0000-000000000001"
        mock_request.ulid = "01ARZ3NDEKTSV4RRFFQ69G5F"

        svc_instance = AsyncMock()
        svc_instance.create = AsyncMock(return_value=mock_request)
        svc_instance.save_conversation = AsyncMock()
        MockRequestSvc.return_value = svc_instance
        MockAuditSvc.return_value = AsyncMock()
        MockAuditSvc.return_value.log = AsyncMock()

        with patch("app.api.v1.agent.get_db"):
            from sqlalchemy.ext.asyncio import AsyncSession
            mock_db = AsyncMock(spec=AsyncSession)
            mock_db.begin.return_value.__aenter__ = AsyncMock(return_value=None)
            mock_db.begin.return_value.__aexit__ = AsyncMock(return_value=False)

            response = await client.post(
                "/api/v1/agent/chat",
                json={
                    "message": "I need write access to payments-service",
                    "requester_email": "john@company.com",
                },
                headers={"Content-Type": "application/json"},
            )

    assert response.status_code == 200
    data = response.json()
    assert "request_id" in data
    assert "session_id" in data
    assert data["parsed_intent"]["intent_type"] == "access_request"
    assert data["parsed_intent"]["requires_approval"] is True


@pytest.mark.asyncio
async def test_chat_endpoint_rejects_empty_message(client):
    response = await client.post(
        "/api/v1/agent/chat",
        json={"message": ""},
    )
    assert response.status_code == 422
