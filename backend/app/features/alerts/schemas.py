"""Pydantic schemas for alerts."""

import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.features.alerts.models import AlertSeverity, AlertStatus


class AlertCreate(BaseModel):
    """A new alert.

    `alert_type` is free text rather than an enum so later milestones can
    introduce types without a migration. `machine_id` is optional because
    some alerts are about a product or a site rather than one machine.

    There is deliberately no de-duplication here. A job that should not
    raise the same warning twice can ask `GET /alerts?status=open&...`
    first; how often to re-warn is the job's policy, not the API's.
    """

    alert_type: str = Field(min_length=1, max_length=64)
    severity: AlertSeverity
    message: str = Field(min_length=1, max_length=1000)
    machine_id: uuid.UUID | None = None


class AlertUpdate(BaseModel):
    status: AlertStatus | None = None
    severity: AlertSeverity | None = None
    message: str | None = Field(default=None, min_length=1, max_length=1000)


class AlertRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    machine_id: uuid.UUID | None
    alert_type: str
    severity: AlertSeverity
    message: str
    status: AlertStatus
    created_at: datetime.datetime
    updated_at: datetime.datetime
