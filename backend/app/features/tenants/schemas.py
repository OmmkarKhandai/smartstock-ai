"""Pydantic schemas for the tenants feature."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.core.money import CURRENCY_PATTERN
from app.core.timezones import MAX_TIMEZONE_LENGTH, is_valid_timezone
from app.features.tenants.models import BusinessType


def _known_timezone(value: str) -> str:
    """Reject a timezone the system does not know.

    Validated here rather than left to Postgres. An unknown name only
    fails when the takings report runs `AT TIME ZONE` on it, which turns
    one bad PATCH into a broken report later — far from the request that
    caused it, and for everyone in the tenant.
    """
    if not is_valid_timezone(value):
        raise ValueError(
            f"unknown timezone {value!r}; expected an IANA name like 'Asia/Kolkata'"
        )
    return value


Timezone = Annotated[
    str, Field(max_length=MAX_TIMEZONE_LENGTH), AfterValidator(_known_timezone)
]


class TenantUpdate(BaseModel):
    name: str | None = None
    currency: str | None = Field(default=None, pattern=CURRENCY_PATTERN)
    # Changeable: a shop that starts as one thing and grows into another
    # should not have to abandon its data to say so. Admin-only, like
    # the name, because it changes what the app offers everyone else.
    business_type: BusinessType | None = None
    # Which day a sale counts towards. Admin-only for the same reason as
    # the others: it changes a number every person in the tenant reads.
    timezone: Timezone | None = None


class TenantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    business_type: BusinessType
    currency: str
    timezone: str
    created_at: datetime
    updated_at: datetime
