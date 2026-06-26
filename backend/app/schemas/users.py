from datetime import datetime

from pydantic import BaseModel, EmailStr


class UserCreate(BaseModel):
    email: str
    name: str
    role: str = "developer"
    github_username: str | None = None
    team: str | None = None


class UserUpdate(BaseModel):
    name: str | None = None
    role: str | None = None
    github_username: str | None = None
    team: str | None = None
    is_active: bool | None = None


class UserResponse(BaseModel):
    email: str
    name: str
    role: str
    github_username: str | None
    team: str | None
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}
