import structlog
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.schemas.users import UserCreate, UserResponse, UserUpdate
from app.services.user_service import UserService

router = APIRouter()
logger = structlog.get_logger()


@router.post("", response_model=UserResponse, status_code=201)
async def create_user(payload: UserCreate, db: AsyncSession = Depends(get_db)):
    async with db.begin():
        svc = UserService(db)
        existing = await svc.get_by_email(payload.email)
        if existing:
            raise HTTPException(status_code=409, detail=f"User {payload.email} already exists")
        user = await svc.create(
            email=payload.email,
            name=payload.name,
            role=payload.role,
            github_username=payload.github_username,
            team=payload.team,
        )
    return UserResponse.model_validate(user)


@router.get("", response_model=list[UserResponse])
async def list_users(db: AsyncSession = Depends(get_db)):
    async with db.begin():
        svc = UserService(db)
        users = await svc.list_all()
    return [UserResponse.model_validate(u) for u in users]


@router.patch("/{email}", response_model=UserResponse)
async def update_user(email: str, payload: UserUpdate, db: AsyncSession = Depends(get_db)):
    async with db.begin():
        svc = UserService(db)
        updates = payload.model_dump(exclude_none=True)
        user = await svc.update(email, **updates)
        if not user:
            raise HTTPException(status_code=404, detail=f"User {email} not found")
    return UserResponse.model_validate(user)
