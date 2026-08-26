"""The record that makes logging out mean something.

Until this table existed, `POST /auth/logout` cleared the browser's
cookies and nothing else. That covers the ordinary case — the browser
forgets, so the next request is unauthenticated — but it is not
revocation. A JWT is valid because it is *signed*, not because the
server remembers issuing it, so a token already copied somewhere else
kept working until it expired no matter how firmly its owner logged out.
That is exactly the situation someone is in when they log out *because*
they think the token leaked.

**A denylist, not a session table.** The alternative was a row per login
that every request checks and logout deletes. That is more machinery for
the same guarantee: it writes a row on the common path (logging in) to
catch the rare one (logging out), and the row has to be cleaned up
either way. Here a row appears only when a token is actually revoked,
which for most accounts is never.

**Rows are garbage after `expires_at`.** A revoked token that has also
expired is refused by the signature check alone, so keeping its row buys
nothing. `purge_expired_revocations` drops them; see the note there for
why it runs on logout rather than on a schedule.
"""

import datetime
import uuid

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import CreatedAtMixin, TenantScopedMixin, UUIDPrimaryKeyMixin


class RevokedToken(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    __tablename__ = "revoked_tokens"

    # The token's own `jti` claim. Unique because revoking the same
    # token twice is a thing that genuinely happens — a logout retried
    # on a flaky connection — and the second attempt must be harmless
    # rather than a 500.
    jti: Mapped[str] = mapped_column(nullable=False, unique=True, index=True)

    # Whose token it was. Not used for the check itself, which is by jti
    # alone, but without it the table cannot answer "has anything been
    # revoked for this account?" — and that is the first question asked
    # when an account is suspected of being compromised.
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True
    )

    # When the token would have expired on its own. This is what makes
    # the table self-limiting: past this moment the row is redundant,
    # because the signature check already refuses the token.
    expires_at: Mapped[datetime.datetime] = mapped_column(nullable=False, index=True)
