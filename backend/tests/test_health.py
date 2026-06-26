from unittest.mock import AsyncMock, patch

import pytest


@pytest.mark.asyncio
async def test_health_returns_200(client):
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "OpsPilot" in data["message"]


@pytest.mark.asyncio
async def test_readiness_returns_degraded_without_services(client):
    with patch("app.api.v1.health.AsyncSessionLocal") as mock_session, \
         patch("app.api.v1.health.aioredis") as mock_redis:

        mock_session.return_value.__aenter__ = AsyncMock(side_effect=Exception("no db"))
        mock_redis.from_url.return_value.ping = AsyncMock(side_effect=Exception("no redis"))
        mock_redis.from_url.return_value.aclose = AsyncMock()

        response = await client.get("/api/v1/health/ready")

    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "degraded"
