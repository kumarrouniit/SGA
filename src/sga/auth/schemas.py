from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, SecretStr, field_validator

from sga.auth.security import normalize_login_name
from sga.schemas import StrictModel


class LoginRequest(StrictModel):
    login_name: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("login_name")
    @classmethod
    def normalize_login(cls, value: str) -> str:
        normalized = normalize_login_name(value)
        if not 1 <= len(normalized) <= 128:
            raise ValueError("login name must contain 1 to 128 characters")
        return normalized


class AccountCreateRequest(StrictModel):
    login_name: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=160)
    role: Literal["administrator", "operator"]
    initial_password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("login_name")
    @classmethod
    def normalize_login(cls, value: str) -> str:
        normalized = normalize_login_name(value)
        if not 1 <= len(normalized) <= 128:
            raise ValueError("login name must contain 1 to 128 characters")
        return normalized

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("display name is required")
        return cleaned


class AccountUpdateRequest(StrictModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=160)
    is_enabled: bool | None = None

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("display name cannot be blank")
        return cleaned


class AccountRoleRequest(StrictModel):
    role: Literal["administrator", "operator"]


class AccountResponse(StrictModel):
    account_id: UUID
    login_name: str
    display_name: str
    roles: list[Literal["administrator", "operator"]]
    is_enabled: bool
    password_reset_required: bool
    created_at: datetime


class AccountPage(StrictModel):
    items: list[AccountResponse]
    limit: int
    offset: int


class SessionResponse(StrictModel):
    authenticated: Literal[True]
    account: AccountResponse
    expires_at: datetime
