from datetime import datetime
from typing import Annotated

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
)


def normalize_email(value: object) -> object:
    if isinstance(value, str):
        return value.strip().lower()
    return value

Email = Annotated[EmailStr, BeforeValidator(normalize_email)]
Username = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=50),
]
NewPassword = Annotated[str, Field(min_length=8, max_length=128)]


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    username: Username
    password: NewPassword


class AdminUserCreate(UserCreate):
    is_admin: bool = False


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    password: str = Field(min_length=1, max_length=128)


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email | None = None
    username: Username | None = None
    password: NewPassword | None = None
    is_admin: bool | None = None
    is_active: bool | None = None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: Email
    username: str
    is_admin: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime
