from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://proposals:proposals@localhost:5433/proposals"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None
    qdrant_prefix: str = ""  # collections <prefix>items / <prefix>subjects, so deployments can share one Qdrant

    # The firm this deployment drafts for: a folder with its profile, categories, prompts and data files
    # (relative to the repo, or absolute). See firms/README.md.
    firm_dir: str = "firms/demo"

    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-sonnet-5-5"  # reads the brief and picks from the candidates

    app_env: str = "dev"  # dev | production (production refuses to start without sign-in or demo mode set up)

    # Google Sign-In (OIDC). Sign-in is off in dev when the client id is unset.
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: str | None = None
    allowed_emails: str = ""  # comma-separated: who may sign in
    admin_emails: str = ""  # comma-separated: who may open the admin page (with sign-in off, the dev user may)
    session_secret: str | None = None  # signs the session cookie
    public_base_url: str | None = None  # e.g. https://proposals.example.com (OAuth redirect + secure cookie)

    # similar past proposals: close calls go to recent ones
    similar_recent_from: int = 2024
    similar_old_until: int = 2021
    similar_recency_bonus: float = 0.02  # added to / subtracted from cosine similarity

    # embeddings: "gemma" (in this process, sentence-transformers) | "remote" (the embedding service, so the web
    # process holds no model: EMBEDDINGS_URL + EMBEDDINGS_TOKEN)
    embeddings_provider: str = "gemma"
    embeddings_url: str | None = None
    embeddings_token: str | None = None  # shared secret between the web process and the embedding service
    embeddings_model: str = "google/embeddinggemma-300m"
    embeddings_dim: int = 512
    hf_token: str | None = None  # embeddinggemma is gated on Hugging Face

    # Public demo (DEMO.md): anonymous visitors instead of sign-in, each seeing only their own drafts; Claude calls
    # capped per visitor and per day; visitor drafts deleted after demo_retention_hours.
    demo_mode: bool = False
    demo_password: str | None = None  # optional shared password; unset = open to anyone with the link
    demo_daily_drafts: int = 60  # drafts + revisions per UTC day, all visitors together
    demo_visitor_drafts: int = 6  # drafts + revisions per visitor per UTC day
    demo_retention_hours: float = 24
    # bot check instead of the password (Cloudflare Turnstile): set both keys. If a password is set too, it wins.
    turnstile_site_key: str | None = None
    turnstile_secret_key: str | None = None

    @field_validator("database_url")
    @classmethod
    def _psycopg3(cls, v: str) -> str:
        """Hosts hand out postgres:// or postgresql:// URLs; this app uses the psycopg 3 driver."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @property
    def auth_enabled(self) -> bool:
        return bool(self.google_oauth_client_id)

    @property
    def allowed_email_set(self) -> set[str]:
        return {e.strip().lower() for e in self.allowed_emails.split(",") if e.strip()}

    def is_admin(self, email: str | None) -> bool:
        if self.demo_mode:  # anonymous visitors: the admin page saves settings and prompt text for everyone
            return False
        if not self.auth_enabled:
            return True
        return bool(email) and email.lower() in {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}

    def check_production(self) -> None:
        if self.app_env != "production":
            return
        if self.demo_mode:  # visitors are anonymous: no sign-in, but signed, secure session cookies
            missing = [n for n in ("session_secret", "public_base_url") if not getattr(self, n)]
            if self.turnstile_site_key or self.turnstile_secret_key:  # half a setup would lock every visitor out
                missing += [n for n in ("turnstile_site_key", "turnstile_secret_key") if not getattr(self, n)]
        else:
            missing = [n for n in ("google_oauth_client_id", "google_oauth_client_secret", "session_secret",
                                   "public_base_url") if not getattr(self, n)]
            if not self.allowed_email_set:
                missing.append("allowed_emails")
        if missing:
            raise RuntimeError(f"APP_ENV=production but not set: {', '.join(m.upper() for m in missing)}")


@lru_cache
def get_settings() -> Settings:
    return Settings()


def firm_path(*parts: str) -> Path:
    """A file of the firm's folder: firm_path("data", "catalog.toml") -> <FIRM_DIR>/data/catalog.toml."""
    return (ROOT / get_settings().firm_dir).joinpath(*parts)
