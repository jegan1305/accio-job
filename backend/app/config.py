"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Typed settings for Twiggy Genie backend (M1 subset + locked defaults)."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(min_length=1)
    dataset_dir: Path = PROJECT_ROOT / "data" / "twiggy_genie_v1"

    # Pricing defaults (approved initial assumption: ₹0, configurable)
    delivery_fee_inr: int = 0
    tax_rate_percent: float = 0.0

    # ETA & safety thresholds
    eta_avg_speed_kmh: float = 22.0
    eta_buffer_minutes: int = 5
    high_value_threshold_inr: int = 2000
    confirmation_ttl_seconds: int = 300

    # Order lifecycle simulator
    order_simulator_enabled: bool = True
    order_sim_step_seconds: int = 15
    order_sim_auto_worker_enabled: bool = True
    order_sim_poll_interval_seconds: float = 1.0

    # Eval token endpoint (POST /api/eval/token)
    eval_token_endpoint_enabled: bool = True
    eval_token_ttl_seconds: int = 3600

    # CORS origins for Next.js frontend (Milestone 5)
    cors_allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # MCP Streamable HTTP server (Milestone 3)
    mcp_enabled: bool = True
    mcp_path: str = "/mcp"
    mcp_allowed_hosts: str = "127.0.0.1:*,localhost:*,testserver"

    # LLM & Agent configuration (Milestone 4; Gemini free tier default)
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    agent_mcp_url: str = ""
    agent_api_base_url: str = ""

    def resolved_dataset_dir(self) -> Path:
        if self.dataset_dir.is_absolute():
            return self.dataset_dir
        return PROJECT_ROOT / self.dataset_dir


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
