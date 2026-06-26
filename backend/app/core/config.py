from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Application
    APP_NAME: str = "OpsPilot AI"
    APP_VERSION: str = "0.1.0"
    APP_ENV: str = "development"
    SECRET_KEY: str = "dev-secret-key-change-in-production"
    ALLOWED_ORIGINS: List[str] = ["http://localhost:3000", "http://localhost:8000"]

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://opspilot:opspilot@postgres:5432/opspilot"
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20

    # Redis
    REDIS_URL: str = "redis://redis:6379/0"

    # Gemini
    GOOGLE_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"

    # Cost tracking (Gemini 2.0 Flash per-token rates)
    GEMINI_COST_PER_INPUT_TOKEN: float = 0.000000075   # $0.075 per 1M tokens
    GEMINI_COST_PER_OUTPUT_TOKEN: float = 0.0000003    # $0.30 per 1M tokens

    # GitHub
    GITHUB_TOKEN: str = ""
    GITHUB_ORG: str = "jarvisconsulting"

    # Gmail OAuth2
    GMAIL_CREDENTIALS_PATH: str = "/app/credentials/gmail_credentials.json"
    GMAIL_TOKEN_PATH: str = "/app/credentials/gmail_token.json"
    GMAIL_MAILBOX: str = "me"
    GMAIL_FETCH_DAYS: int = 2  # Only fetch emails from the last N days

    # Logging
    LOG_LEVEL: str = "INFO"


settings = Settings()
