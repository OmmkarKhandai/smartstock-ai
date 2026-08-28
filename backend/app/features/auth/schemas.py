"""Pydantic schemas for the auth feature."""

import uuid

from pydantic import BaseModel, EmailStr, Field

from app.features.tenants.models import BusinessType
from app.features.users.schemas import UserRead

# bcrypt ignores anything past 72 bytes, so accepting longer passwords
# would be misleading. 8 is a floor, not a serious policy.
_PASSWORD = Field(min_length=8, max_length=72)


class SignupRequest(BaseModel):
    """Creates a brand-new tenant and its first admin in one step."""

    tenant_name: str = Field(min_length=1)
    # Required, and deliberately not defaulted. A default would mean
    # guessing every account is a vending operator and silently shaping
    # the whole app around that guess — the exact thing this field is
    # here to stop. OTHER is the escape hatch for anyone who does not
    # see themselves in the list.
    business_type: BusinessType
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


class ChangePasswordRequest(BaseModel):
    """Changing your own password (M15).

    `current_password` is required even though the caller already proved
    who they are. A bearer token is not the same evidence as knowing the
    password: someone holding a token taken through XSS could otherwise
    set a new password, sign the real owner out of every session, and
    keep the account. Asking for the old one means a stolen token alone
    is not enough to take an account over.
    """

    current_password: str
    new_password: str = _PASSWORD


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class SignupResponse(BaseModel):
    """Returned once at signup so the client knows both new IDs."""

    user: UserRead
    access_token: str
    token_type: str = "bearer"
