"""Pydantic schemas for the users feature."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.features.users.models import UserRole

# Mirrors the bcrypt 72-byte ceiling enforced in app.core.security.
_PASSWORD = Field(min_length=8, max_length=72)


class UserRead(BaseModel):
    """The public shape of a user — note hashed_password is absent."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    email: EmailStr
    full_name: str | None
    role: UserRole
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    """An admin creating another user inside their own tenant.

    There is deliberately no tenant_id field — it is taken from the
    caller's token, so an admin cannot create users in someone else's
    tenant by editing the request body.
    """

    email: EmailStr
    password: str = _PASSWORD
    full_name: str | None = None
    role: UserRole = UserRole.STAFF


class UserUpdate(BaseModel):
    full_name: str | None = None
    role: UserRole | None = None
    is_active: bool | None = None
