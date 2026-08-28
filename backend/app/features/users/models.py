"""User model.

Schema only for M2 — authentication and RBAC logic (password hashing,
login, permission checks) are M3 scope. `role` and `hashed_password`
exist now purely as columns so later milestones and other tables
(e.g. stock_movements.moved_by) have something to reference.
"""

import datetime
import enum

from sqlalchemy import Boolean, Enum, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin


class UserRole(str, enum.Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    STAFF = "staff"


class User(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tenant_id", "email"),)

    email: Mapped[str] = mapped_column(nullable=False)
    hashed_password: Mapped[str] = mapped_column(nullable=False)
    full_name: Mapped[str | None] = mapped_column(nullable=True)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role"), nullable=False, default=UserRole.STAFF
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # The moment every token issued before it stopped counting (M15).
    #
    # `revoked_tokens` names ONE token, which is what logging out of a
    # laptop should do — it must not sign the same person out of the
    # till. Changing a password is the opposite case: if it is being
    # changed *because* it leaked, every session anywhere has to die,
    # and a denylist cannot express that without a row per issued token,
    # which is the session table the denylist exists to avoid.
    #
    # So one nullable timestamp instead. A token whose `iat` predates it
    # is refused, which revokes all of them at once and costs one column
    # rather than a row per login. NULL means "nothing has ever
    # invalidated this account's sessions", which is true of almost
    # every account forever.
    sessions_valid_from: Mapped[datetime.datetime | None] = mapped_column(
        nullable=True
    )
