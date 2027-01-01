import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
# The free plan gives the light models about 500 questions a day and an answer in a second or two. The big ones get 20 a
# day and are often slow or busy, so they only help out
GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash")


class Settings(BaseSettings):
    """Runtime settings, read from environment variables or backend/.env."""

    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_url: str = Field(..., description="Backend PostgreSQL connection string")
    staff_database_url: str | None = Field(
        None, description="Optional separate connection for staff review and publication"
    )
    db_pool_min: int = 1
    db_pool_max: int = 10

    jwt_secret: str = Field(..., min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 24

    # Google Gemini: the key alone is enough (https://aistudio.google.com/apikey). OPENAI_API_KEY is for another provider
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_timeout_seconds: float = 30.0
    # Room for the answer plus a reasoning model's thinking, which counts against the same limit
    openai_max_tokens: int = Field(2500, ge=200)
    # Sent only when set. Reasoning models accept e.g. minimal, low, medium, high; others may reject the field
    openai_reasoning_effort: str | None = None
    # Comma-separated models tried in order when the first is overloaded or out of quota.
    # Unset: Gemini gets its light models, which answer when the big ones are overloaded; others none
    openai_fallback_models: str | None = None

    # Comma-separated in .env (a JSON list works too); NoDecode keeps pydantic-settings from requiring JSON
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:8000", "http://127.0.0.1:8000"]
    serve_frontend: bool = True
    frontend_dir: Path = REPO_DIR / "frontend"

    chat_rate_per_minute: int = 20
    auth_rate_per_minute: int = 10
    rate_limit_store: Literal["memory", "database"] = "memory"

    # A new account works after the code sent to its email is typed in
    confirm_email: bool = True
    email_code_minutes: int = Field(15, ge=5, le=60)

    # Email: account codes and password resets
    app_base_url: str = "http://localhost:8000"
    # Where people open the site, when it is not this server (a page on GitHub Pages, for example)
    site_url: str = ""
    # This account becomes a pharmacist when its email is confirmed, so that a new public server has someone who
    # can review box photos without a password anyone else knows
    owner_email: str = ""
    # Behind a host's proxy, the header with the visitor's address that visitors cannot set themselves. Used for rate limits
    client_ip_header: str = ""
    reset_token_minutes: int = Field(30, ge=5, le=24 * 60)
    # A script that sends the email, for hosts that block mail ports (deploy/google-mail.gs). Used before SMTP
    mail_hook_url: str = ""
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "PharmaAssistant <no-reply@pharmaassist.example>"
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    smtp_timeout_seconds: float = 15.0

    # How long the answer to a first question is kept in memory for the next person who asks the same. 0 turns it off
    answer_cache_minutes: int = Field(default=360, ge=0)
    # Turns on the setup page (routers/setup.py). The launcher makes a new one at every start; never set it on a public server
    setup_token: str = ""

    # Machine translation of label text (Arabic answers and label pages)
    translation_provider: Literal["auto", "none", "libretranslate", "llm"] = "auto"
    libretranslate_url: str | None = None
    libretranslate_api_key: str | None = None

    # Look in openFDA, MedlinePlus and Wikipedia for what our own data does not have. Only the name of the
    # medicine or topic is sent
    web_lookup: bool = True
    web_timeout_seconds: float = Field(7.0, ge=1, le=30)

    # Photo search: auto (the box classifier with OCR when its model is installed, else OCR alone),
    # ocr (Tesseract), none, or package.module:name for your own model (docs/photo-search.md)
    image_recognizer: str = "auto"
    image_max_bytes: int = Field(8 * 1024 * 1024, ge=100_000, le=40 * 1024 * 1024)
    image_rate_per_minute: int = 20
    photo_model_dir: str = ""            # empty: backend/models/box-classifier
    photo_min_confidence: float = Field(0.5, ge=0, le=1)

    # At start, load data/palestine when it changed, and add label snapshots from data/openfda that a
    # dev-publish database does not have yet
    bundled_updates: bool = True

    # Pharmacy offers older than this are not shown
    offer_max_age_days: int = Field(30, ge=1, le=365)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value):
        if isinstance(value, str):
            if value.strip().startswith("["):
                return json.loads(value)
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def use_gemini(self):
        """GEMINI_API_KEY fills in the rest."""
        if self.gemini_api_key and not self.openai_api_key:
            given = self.model_fields_set
            self.openai_api_key = self.gemini_api_key
            if "openai_base_url" not in given or "api.openai.com" in self.openai_base_url:
                self.openai_base_url = "https://generativelanguage.googleapis.com/v1beta"
            if "openai_model" not in given or self.openai_model.startswith("gpt-"):
                self.openai_model = GEMINI_MODELS[0]
            if not self.openai_reasoning_effort:
                self.openai_reasoning_effort = "low"
        return self

    @property
    def gemini(self) -> bool:
        """Google's own service, which has its own way of asking (services/llm.py)."""
        return "generativelanguage.googleapis.com" in self.openai_base_url

    @property
    def llm_models(self) -> list[str]:
        """The configured model, then its fallbacks."""
        extra = self.openai_fallback_models
        if extra is None:
            extra = ",".join(GEMINI_MODELS) if self.gemini else ""
        return list(dict.fromkeys([self.openai_model, *(m.strip() for m in extra.split(",") if m.strip())]))

    @property
    def llm_enabled(self) -> bool:
        return bool(self.openai_api_key)

    @property
    def mail_from(self) -> str:
        """The sender. A mailbox such as Gmail only sends as itself, so its address is the default."""
        if "smtp_from" not in self.model_fields_set and self.smtp_username and "@" in self.smtp_username:
            return f"PharmaAssistant <{self.smtp_username}>"
        return self.smtp_from

    @property
    def page(self) -> str:
        return self.site_url or f"{self.app_base_url.rstrip('/')}/prototype/"

    @property
    def on_this_computer(self) -> bool:
        """The site is used on the computer it runs on, by someone who can also see the server's window."""
        return urlsplit(self.app_base_url).hostname in ("localhost", "127.0.0.1")

    @property
    def mail_mode(self) -> str:
        return "smtp" if self.smtp_host or self.mail_hook_url else "log"

    @property
    def translation_mode(self) -> str:
        provider = self.translation_provider
        if provider == "auto":
            return "libretranslate" if self.libretranslate_url else ("llm" if self.llm_enabled else "none")
        if (provider == "libretranslate" and not self.libretranslate_url) or (provider == "llm" and not self.llm_enabled):
            return "none"
        return provider


@lru_cache
def get_settings() -> Settings:
    return Settings()
