import sys

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    openrouter_api_key: str = Field(min_length=1)
    openrouter_model: str = Field(min_length=1)
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    database_url: str = Field(min_length=1)
    redis_url: str = Field(min_length=1)
    minio_endpoint: str = Field(min_length=1)
    minio_root_user: str = Field(min_length=1)
    minio_root_password: str = Field(min_length=1)
    minio_bucket: str = Field(min_length=1)
    jwt_secret: str = Field(min_length=1)
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 60 * 60 * 24 * 7
    auth_rate_limit_per_minute: int = 20
    mock_llm: bool = False
    mock_mcp: bool = False
    graph_timeout_seconds: int = 120
    graph_recursion_limit: int = 40
    max_critic_revisions: int = 3
    max_tokens_per_run: int = 16000
    max_tokens_per_day: int = 200000
    max_supervisor_hops: int = 6
    memory_token_budget: int = 4000
    memory_turns_ttl_seconds: int = 60 * 60 * 24
    memory_max_turns: int = 20
    openrouter_embedding_model: str = "openai/text-embedding-3-small"
    embedding_dimensions: int = 1536
    rag_top_k: int = 4
    sandbox_path: str = "/sandbox"
    mcp_filesystem_url: str = "http://mcp-filesystem:8000"
    mcp_github_url: str = "http://mcp-github:8000"
    github_personal_access_token: str = ""
    github_default_repo: str = ""
    require_strong_secrets: bool = False
    grafana_admin_password: str = ""

    @property
    def checkpoint_dsn(self) -> str:
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        sys.stderr.write("Missing required environment variables. Check .env against .env.example.\n")
        sys.stderr.write(str(exc) + "\n")
        raise SystemExit(1) from exc


settings = load_settings()
