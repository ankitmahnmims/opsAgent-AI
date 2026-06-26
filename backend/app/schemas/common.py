from typing import Any

from pydantic import BaseModel


class BaseResponse(BaseModel):
    success: bool = True
    message: str = "OK"


class ErrorResponse(BaseModel):
    success: bool = False
    error: str
    detail: Any = None
