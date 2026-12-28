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
    # Where Slack lives. Change only for Slack GovSlack (slack-gov.com) or a local test double.
    SLACK_API_URL: str = "https://slack.com/api/"
    SLACK_AUTHORIZE_URL: str = "https://slack.com/oauth/v2/authorize"
    SLACK_REDIRECT_URI: str = ""
    # history scopes are required to read messages; channels:join lets the app join public channels it is asked to report on
    SLACK_SCOPES: str = "channels:read,channels:history,channels:join,groups:read,groups:history,chat:write,users:read"

    # Automatic reports. Turn off in extra API replicas if you run a separate worker.
    SCHEDULER_ENABLED: bool = True
    # Apply database migrations when the app starts. Turn off if you run `alembic upgrade head` yourself.
    RUN_MIGRATIONS_ON_START: bool = True
    # How far back the first sync of a channel reaches.
    FIRST_SYNC_DAYS: int = 30
    SCHEDULER_INTERVAL_SECONDS: int = 60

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
    # Shown on the privacy and terms pages: who runs this server, and how to reach them.
    OPERATOR_NAME: str = "the team that runs this Auto-Reporter server"
    CONTACT_EMAIL: str = ""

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
