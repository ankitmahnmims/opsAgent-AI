import uuid

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User

logger = structlog.get_logger()


class UserService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_email(self, email: str) -> User | None:
        result = await self.db.execute(
            select(User).where(User.email == email.lower(), User.is_active == True)
        )
        return result.scalar_one_or_none()

    async def create(
        self,
        email: str,
        name: str,
        role: str = "developer",
        github_username: str | None = None,
        team: str | None = None,
    ) -> User:
        user = User(
            email=email.lower(),
            name=name,
            role=role,
            github_username=github_username,
            team=team,
        )
        self.db.add(user)
        await self.db.flush()
        logger.info("user_created", email=email, role=role)
        return user

    async def get_or_create(self, email: str, name: str = "") -> User:
        user = await self.get_by_email(email)
        if not user:
            user = await self.create(
                email=email,
                name=name or email.split("@")[0],
                role="developer",
            )
        return user

    async def update(self, email: str, **kwargs) -> User | None:
        user = await self.get_by_email(email)
        if not user:
            return None
        for key, value in kwargs.items():
            if hasattr(user, key):
                setattr(user, key, value)
        await self.db.flush()
        logger.info("user_updated", email=email, fields=list(kwargs.keys()))
        return user

    async def is_manager(self, email: str) -> tuple[bool, User | None]:
        user = await self.get_by_email(email)
        if user and user.role == "manager" and user.is_active:
            return True, user
        return False, None

    async def list_all(self) -> list[User]:
        result = await self.db.execute(select(User).order_by(User.created_at.desc()))
        return list(result.scalars().all())
