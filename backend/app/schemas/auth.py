from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, field_validator


class LoginRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class RequestPasswordResetRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    note: Optional[str] = Field(default=None, max_length=255)


class SetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


class ChangeOwnPasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class UpdateOwnProfileRequest(BaseModel):
    """Self-serve contact + optional password. Name / role / others are forbidden."""

    model_config = {"extra": "forbid"}

    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=40)
    current_password: Optional[str] = Field(default=None, min_length=1, max_length=128)
    new_password: Optional[str] = Field(default=None, min_length=8, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def blank_email(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("phone", mode="before")
    @classmethod
    def blank_phone(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value


class FulfillPasswordResetRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    id: int
    username: str
    email: Optional[str] = None
    phone: Optional[str] = None
    access_password: Optional[str] = None
    role: str
    investor_id: int
    investor_name: str
    is_manager: bool
    is_active: bool = True
    must_reset_password: bool
    has_password: bool
    last_login_at: Optional[datetime] = None
    password_set_at: Optional[datetime] = None
    # Only on password change: a fresh token for the session that made the change.
    access_token: Optional[str] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class MessageOut(BaseModel):
    message: str


class LoginAlertOut(BaseModel):
    id: int
    user_id: int
    investor_id: int
    email: str
    display_name: str
    logged_in_at: datetime
    read_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class PasswordResetRequestOut(BaseModel):
    id: int
    user_id: int
    username: str
    display_name: str
    status: str
    note: Optional[str] = None
    created_at: datetime
    resolved_at: Optional[datetime] = None
    resolved_by_user_id: Optional[int] = None

    model_config = {"from_attributes": True}


class UpdateUserRequest(BaseModel):
    username: Optional[str] = Field(default=None, min_length=2, max_length=64)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=40)
    role: Optional[str] = Field(default=None, pattern="^(manager|investor)$")
    is_active: Optional[bool] = None
    investor_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    new_password: Optional[str] = Field(default=None, min_length=8, max_length=128)

    @field_validator("username")
    @classmethod
    def username_chars(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        from app.services.auth_service import validate_username

        return validate_username(value)


class CreateAccessUserRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    email: Optional[EmailStr] = None
    role: str = Field(default="investor", pattern="^(manager|investor)$")
    phone: Optional[str] = None
    notes: Optional[str] = None


class EmailOutboxOut(BaseModel):
    id: int
    to_email: str
    subject: str
    body: str
    kind: str
    created_at: datetime
    meta_json: Optional[str] = None

    model_config = {"from_attributes": True}
