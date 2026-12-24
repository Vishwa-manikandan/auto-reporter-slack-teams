from pydantic_settings import BaseSettings
from typing import List


class Settings(BaseSettings):
    APP_NAME: str = "Auto-Reporter"
    DEBUG: bool = False
    DATABASE_URL: str = "sqlite:///./autoreporter.db"
    CORS_ORIGINS: List[str] = ["http://localhost:3000", "http://localhost:8000"]

    # Slack
    SLACK_CLIENT_ID: str = ""
    SLACK_CLIENT_SECRET: str = ""
    SLACK_SIGNING_SECRET: str = ""
    SLACK_API_TIMEOUT: float = 30.0
    SLACK_REDIRECT_URI: str = ""
    # history scopes are required to read messages; channels:join lets the app join public channels it is asked to report on
    SLACK_SCOPES: str = "channels:read,channels:history,channels:join,groups:read,groups:history,chat:write,users:read"

    # Customer accounts and sessions
    SESSION_COOKIE_NAME: str = "ar_session"
    SESSION_TTL_HOURS: int = 24 * 14
    # Browsers only send Secure cookies over https. Set to false for plain-http local development.
    SESSION_COOKIE_SECURE: bool = True
    ALLOW_SIGNUP: bool = True
    LOGIN_MAX_FAILURES: int = 10
    LOGIN_WINDOW_MINUTES: int = 15
    # Customers confirm their email before they can connect Slack or create reports.
    REQUIRE_EMAIL_VERIFICATION: bool = True
    VERIFY_TOKEN_TTL_HOURS: int = 48
    RESET_TOKEN_TTL_MINUTES: int = 60
    INVITE_TTL_DAYS: int = 7
    # Public address of the app, used to build links in emails (no trailing slash).
    APP_BASE_URL: str = "http://localhost:8000"

    # Email. "smtp" sends real mail; "console" writes emails to the server log
    # and is only for local development.
    EMAIL_BACKEND: str = "console"
    EMAIL_FROM: str = "Auto-Reporter <no-reply@localhost>"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    # starttls (port 587), ssl (port 465) or none
    SMTP_SECURITY: str = "starttls"

    # OAuth
    TOKEN_ENCRYPTION_KEY: str = ""
    OAUTH_STATE_TTL_SECONDS: int = 600

    # AI
    # rules = built-in deterministic extractor (no API key); or anthropic | openai | ollama
    AI_PROVIDER: str = "rules"
    AI_API_KEY: str = ""
    AI_MODEL: str = ""
    AI_API_BASE_URL: str = ""
    AI_REQUEST_TIMEOUT: float = 60.0
    AI_MAX_OUTPUT_TOKENS: int = 1024
    AI_RETRY_LIMIT: int = 2
    BHARATCODE_API_KEY: str = ""

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
