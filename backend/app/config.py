from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"

    supabase_url: str
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    supabase_jwt_issuer: str = ""
    supabase_jwks_url: str = ""

    cors_origins: str = "http://localhost:5173"

    openai_api_key: str = ""
    openai_chat_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    langsmith_tracing: bool = False
    langsmith_api_key: str = ""
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_project: str = "default"
    langsmith_agent_id: str = ""
    langsmith_agent_environment: str = ""
    history_limit: int = Field(default=3, ge=1, le=50)
    max_upload_mb: int = Field(default=25, ge=1, le=100)
    embedding_batch_size: int = Field(default=64, ge=1, le=256)
    retrieval_chunk_count: int = Field(default=8, ge=1, le=30)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def jwt_issuer(self) -> str:
        return self.supabase_jwt_issuer or f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return (
            self.supabase_jwks_url
            or f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
