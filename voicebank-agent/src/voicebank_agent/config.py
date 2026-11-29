"""Application settings loaded from environment / .env."""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Gateway
    port: int = 8081
    cors_origins: str = "*"
    log_level: str = "INFO"
    app_name: str = "voicebank_agent"

    # Remote MCP server
    mcp_server_url: str = "https://voicebank-mcp.livelyhill-10964d4e.centralindia.azurecontainerapps.io/mcp"
    mcp_expected_tool_count: int = 11
    mcp_timeout_seconds: float = 60.0

    # Auth
    jwt_secret_key: str = Field(default="dev-insecure-change-me", min_length=8)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 120
    demo_customer_user_id: str = "demo_user_01"
    demo_admin_user_id: str = "admin_01"

    # Gemini
    gemini_api_key: str = "REPLACE_ME"
    text_model: str = "gemini-3.5-flash"
    live_model: str = "gemini-2.5-flash-native-audio-latest"
    google_genai_use_vertexai: str = "FALSE"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()] or ["*"]

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key) and self.gemini_api_key != "REPLACE_ME"

    def export_genai_env(self) -> None:
        """google-genai / ADK read credentials from the process environment."""
        if self.gemini_configured:
            os.environ.setdefault("GOOGLE_API_KEY", self.gemini_api_key)
            os.environ.setdefault("GEMINI_API_KEY", self.gemini_api_key)
        os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", self.google_genai_use_vertexai)


@lru_cache
def get_settings() -> Settings:
    return Settings()
