from fastapi import APIRouter

from app.api.v1 import agent, gmail, health, users

api_router = APIRouter()
api_router.include_router(health.router, tags=["Health"])
api_router.include_router(agent.router, prefix="/agent", tags=["Agent"])
api_router.include_router(gmail.router, prefix="/gmail", tags=["Gmail"])
api_router.include_router(users.router, prefix="/users", tags=["Users"])
