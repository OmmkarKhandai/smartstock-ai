"""Browser session cookies, and the CSRF defence they require.

**Why cookies at all.** The token used to live in `sessionStorage`, which
any injected script can read — one XSS and the attacker has a valid
credential to carry away. An `httpOnly` cookie is not readable from
JavaScript at all, so the same XSS can *act* as the user while the page
is open but cannot steal something to use later or elsewhere. That is a
real reduction in blast radius, not a cure.

**Why cookies then need CSRF protection.** A browser attaches cookies to
requests it makes to this origin *whoever caused them* — including a form
on someone else's site. A bearer token has no such problem, because the
attacker's page cannot read it to attach it. Adding cookie auth
therefore adds an attack that bearer auth did not have, and it has to be
closed in the same change rather than left as a follow-up.

Two layers close it:

1. `SameSite=Lax` — the browser withholds the cookie from cross-site
   POST/PUT/PATCH/DELETE entirely. This alone stops the classic form
   attack.
2. A double-submit CSRF token for mutating requests. The server sets a
   *readable* random value in a second cookie; the page reads it and
   echoes it in the `X-CSRF-Token` header. An attacker's page can cause
   the request but, being a different origin, cannot read the cookie to
   forge the header.

Requests authenticated by an `Authorization` header skip the CSRF check.
Nothing is ambient about a bearer token — it is attached deliberately —
so there is nothing to forge.
"""

import secrets

from fastapi import Response

from app.core.config import settings


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_session_cookies(response: Response, access_token: str) -> str:
    """Attach the session and CSRF cookies. Returns the CSRF token.

    The session cookie is httpOnly; the CSRF cookie deliberately is not,
    because the page has to read it to echo it back. That is safe: it is
    a random value with no authority of its own, useless without the
    session cookie the browser attaches separately.
    """
    csrf_token = new_csrf_token()
    max_age = settings.access_token_expire_minutes * 60

    response.set_cookie(
        key=settings.session_cookie_name,
        value=access_token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        httponly=False,  # deliberately readable — see the docstring
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )
    return csrf_token


def clear_session_cookies(response: Response) -> None:
    """Remove both cookies.

    Logging out is only a client-side act here: the access token stays
    valid until it expires, because nothing records issued tokens. That
    is stated plainly rather than implied — see the logout endpoint.
    """
    for name in (settings.session_cookie_name, settings.csrf_cookie_name):
        response.delete_cookie(
            key=name,
            path="/",
            secure=settings.cookie_secure,
            samesite=settings.cookie_samesite,
        )
