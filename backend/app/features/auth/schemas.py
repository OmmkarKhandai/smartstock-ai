"""Pydantic schemas for the auth feature."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.features.users.models import UserRole

# bcrypt ignores anything past 72 bytes, so accepting longer passwords
# would be misleading. 8 is a floor, not a serious policy.
_PASSWORD = Field(min_length=8, max_length=72)


class SignupRequest(BaseModel):
    """Creates a brand-new tenant and its first admin in one step."""

    tenant_name: str = Field(min_length=1)
    email: EmailStr
    password: str = _PASSWORD
    full_name: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    # Optional because most people belong to exactly one tenant. Emails
    # are only unique per tenant, so when the same address exists in two
    # tenants the caller must say which one they mean.
    tenant_id: uuid.UUID | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    email: EmailStr
    full_name: str | None
    role: UserRole
    is_active: bool
    created_at: datetime


class SignupResponse(BaseModel):
    """Returned once at signup so the client knows both new IDs."""

    user: UserRead
    access_token: str
    token_type: str = "bearer"
