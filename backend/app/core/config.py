"""Application configuration, loaded from environment variables.

Values come from the process environment, falling back to the repo-root
`.env` file for local development. Nothing is hardcoded; secrets live only
in `.env` (which is gitignored).
"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> core -> app -> backend -> <repo root>
_REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Typed settings sourced from the environment / .env file."""

    model_config = SettingsConfigDict(
        env_file=_REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_user: str
    postgres_password: str
    postgres_db: str
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    # Auth (M3). jwt_secret_key has no default on purpose: a signing key
    # that ships in source code is not a secret, and anyone holding it can
    # mint valid tokens. It must come from the environment.
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    # Browsers block cross-origin calls unless the server allows them, and
    # the frontend runs on a different port in development. A comma-
    # separated list rather than "*": the API takes a bearer token, and a
    # wildcard would let any page a user visits call it with their
    # credentials.
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # DEBUG is useful locally and expensive in production, where it logs
    # every SQL statement's surroundings and buries the lines that matter.
    log_level: str = "INFO"

    # Browser session cookies. The access token also comes back in the
    # response body for machine clients (simulator, ml job), which have
    # no cookie jar and no XSS to worry about.
    #
    # cookie_secure MUST be true in production. False here only because
    # a Secure cookie is not sent over plain HTTP, which is what
    # localhost development uses — the same setting that protects the
    # cookie in production would silently break every login in dev.
    cookie_secure: bool = False
    # Lax, not None: the cookie is then withheld from cross-site POSTs,
    # which is most of CSRF handled before the token check even runs.
    # Strict would log users out when arriving from an external link.
    cookie_samesite: str = "lax"
    session_cookie_name: str = "smartstock_session"
    csrf_cookie_name: str = "smartstock_csrf"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def database_url(self) -> str:
        """SQLAlchemy connection URL for Postgres (psycopg2 driver)."""
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


# Single shared settings instance imported across the app.
settings = Settings()
