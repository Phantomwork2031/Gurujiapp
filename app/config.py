"""
Central configuration for AI Guruji.

WHY THIS FILE EXISTS
--------------------
Every secret (API keys, tokens, passwords) comes from ENVIRONMENT VARIABLES,
never from code. Locally those variables are read from a `.env` file (which is
git-ignored). On Render you type them into the dashboard instead.

`pydantic-settings` reads the environment, converts types (e.g. "true" -> True)
and validates them. `SecretStr` wraps secrets so that if you accidentally
print(settings) or log it, you see '**********' instead of the real key.
To use the real value you must deliberately call `.get_secret_value()`.
"""

from functools import lru_cache

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # unknown variables in .env are ignored, not errors
    )

    # --- App -----------------------------------------------------------------
    app_env: str = "development"  # development | production
    app_base_url: str = "http://localhost:8000"
    log_level: str = "INFO"

    # --- Database (Supabase Postgres) ----------------------------------------
    # Paste Supabase's connection string as-is. If it still contains
    # [YOUR-PASSWORD], put the password in DATABASE_PASSWORD and we fill it in.
    database_url: SecretStr | None = None
    database_password: SecretStr | None = None

    # --- LLM providers (Stage 2) ---------------------------------------------
    gemini_api_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None   # owner's alert bot (from @BotFather)
    ntfy_topic: SecretStr | None = None           # or: a secret ntfy.sh topic name
    groq_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    # Models to try, in order, for each provider (comma-separated). If one is
    # retired or busy, the router moves to the next automatically.
    gemini_models: str = "gemini-flash-lite-latest,gemini-3.1-flash-lite"
    groq_models: str = "llama-3.3-70b-versatile,llama-3.1-8b-instant"
    openrouter_models: str = "openrouter/free"
    llm_timeout_seconds: float = 20.0

    # Stage 7 switch: when true, PAID members' chats go ONLY to the paid API
    # below (whose data is not used for training). Free users stay on free tiers.
    llm_paid_mode: bool = False
    paid_llm_api_key: SecretStr | None = None
    paid_llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    paid_llm_model: str = "gemini-3.1-flash-lite"

    # --- Meta / Facebook — OPTIONAL, only for auto-posting reels (Stage 6) ---
    # Chat happens on our own website, so no Messenger webhook is needed.
    meta_app_id: str | None = None
    meta_app_secret: SecretStr | None = None
    meta_page_id: str | None = None
    meta_page_access_token: SecretStr | None = None
    meta_ig_user_id: str | None = None          # Instagram professional account linked to the page
    reels_repo: str = "Phantomwork2031/Gurujiapp"   # where daily reel videos are stored (GitHub releases)
    public_link: str | None = None              # link shown in reels; defaults to APP_BASE_URL
    graph_api_version: str = "v26.0"

    # --- Membership ----------------------------------------------------------
    free_questions: int = 1               # astrology answers before membership is needed
    membership_price: int = 299           # ₹ for 30 days of chat
    report_price: int = 299               # ₹ for the personal yearly report
    report_year: int = 2027

    # --- UPI payments (Stage 4) — your personal UPI ID, verified manually ----
    upi_id: str | None = None             # e.g. yourname@okaxis
    # true only for a BUSINESS (merchant) UPI ID, e.g. from PhonePe Business / Paytm for Business.
    # UPI apps block "pay" links to personal UPI IDs, so for personal IDs we show a QR + ID instead.
    upi_merchant: bool = False
    upi_payee_name: str = "Guruji"        # label shown in the UPI app (your
                                          # bank may still show your real name)

    # --- Admin panel (Stage 5) -----------------------------------------------
    # Kept only in Render's environment settings, never in the code.
    admin_username: str = "admin"
    admin_password: SecretStr | None = None
    session_secret: SecretStr | None = None

    # --- Geocoding (Stage 1) -------------------------------------------------
    # Nominatim's usage policy requires an identifying User-Agent with contact info.
    nominatim_user_agent: str | None = None

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_none(cls, value):
        """Treat `KEY=` (empty) in .env as 'not set' rather than an empty string."""
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    # Supabase project id (the part before .supabase.co in your project URL).
    # Only needed if the pasted line's username is plain "postgres".
    supabase_project_ref: str | None = None

    def database_dsn(self) -> str | None:
        """
        The full database address, built safely from what was pasted:
          - DATABASE_PASSWORD always wins over any password inside the line
          - special characters in the password are encoded
          - Supabase's pooler needs the username "postgres.<project id>";
            if the line only says "postgres", we add the project id
        """
        if self.database_url is None:
            return None
        from urllib.parse import quote, unquote, urlsplit, urlunsplit

        import re

        raw = self.database_url.get_secret_value().strip().strip('"').strip("'")
        # Supabase writes a placeholder in square brackets where the password goes,
        # e.g. [YOUR-PASSWORD] or [YOUR-DATABASE-PASSWORD]. Accept any wording.
        raw = re.sub(r"\[[A-Za-z0-9 _\-]*PASSWORD[A-Za-z0-9 _\-]*\]", "PLACEHOLDER", raw, flags=re.IGNORECASE)
        try:
            parts = urlsplit(raw)
            hostname = parts.hostname
        except ValueError:
            return raw
        if not hostname:
            return raw
        user = unquote(parts.username or "postgres")
        password = unquote(parts.password or "")
        if self.database_password is not None:
            password = self.database_password.get_secret_value().strip()

        ref = (self.supabase_project_ref or "").strip()
        # The shared pooler (aws-0-<region>.pooler.supabase.com) needs "postgres.<project id>".
        if "pooler.supabase.com" in hostname and "." not in user and ref and ref not in hostname:
            user = f"{user}.{ref}"
        netloc = f"{quote(user, safe='.')}:{quote(password, safe='')}"
        netloc += f"@{hostname}" + (f":{parts.port}" if parts.port else "")
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))

    def database_summary(self) -> dict:
        """Non-secret facts about the database line, for the status page."""
        dsn = self.database_dsn()
        if not dsn:
            return {}
        from urllib.parse import unquote, urlsplit
        try:
            parts = urlsplit(dsn)
            parts.hostname
        except ValueError:
            return {"user": "?", "host": "? (line could not be read)", "port": None, "password_set": False}
        pw = unquote(parts.password or "")
        return {"user": unquote(parts.username or ""), "host": parts.hostname or "", "port": parts.port,
                "password_set": bool(pw) and pw not in ("[YOUR-PASSWORD]", "PLACEHOLDER")}

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them (cached) across the whole app."""
    return Settings()
