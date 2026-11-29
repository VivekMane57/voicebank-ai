from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "VoiceBank-MCP-Server"
    app_env: str = "development"
    port: int = 8080
    database_url: str = "sqlite+aiosqlite:///./voicebank_mcp.db"
    mcp_api_key: str = "dev-voicebank-mcp-secret-2026"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def normalized_database_url(self) -> str:
        """Force asyncpg driver and clean unsupported query params for Neon PostgreSQL."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif url.startswith("postgresql+psycopg://"):
            url = url.replace("postgresql+psycopg://", "postgresql+asyncpg://", 1)
        elif url.startswith("postgresql://") and "+asyncpg" not in url:
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)

        url = url.replace("&channel_binding=require", "").replace("?channel_binding=require", "")
        if "sslmode=require" in url:
            url = url.replace("sslmode=require", "ssl=require")
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
