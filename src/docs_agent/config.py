from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    openai_api_key: SecretStr = SecretStr("")
    database_url: str = "postgresql://docs:docs@127.0.0.1:5434/docs"
    test_database_url: str = "postgresql://docs:docs@127.0.0.1:5434/docs_test"
    chat_model: str = "gpt-4.1-mini"
    # Modelo que genera (clasificador + respuesta): la nube por defecto; Ollama solo para comparar (D42).
    llm_provider: Literal["cloud", "ollama"] = "cloud"
    ollama_model: str = "qwen2.5:7b"
    ollama_base_url: str = "http://localhost:11434"
    ollama_timeout_s: float = 300  # por llamada HTTP, sin reintentos
    ollama_context_length: int = 8192  # debe coincidir con OLLAMA_CONTEXT_LENGTH del servidor de Ollama
    embedding_model: str = "text-embedding-3-small"
    fastapi_docs_ref: str = "0.162.0"
    top_k: int = 5
    chunk_max_tokens: int = 800
    chunk_overlap_tokens: int = 100
    ask_daily_token_budget: int = 200_000
    ingest_max_tokens: int = 2_000_000
    no_answer_distance_threshold: float = 0.52  # D21
    mcp_budget_scope: Literal["mcp", "ask", "eval"] = "mcp"  # D29, D39
    mcp_daily_token_budget: int = 100_000
    eval_daily_token_budget: int = 600_000  # D39
    ask_rate_limit_per_hour: int = 20  # por IP; 0 = desactivado
    trusted_proxy_ips: str = ""  # IPs/CIDR separados por comas, o "*"; vacío = no confiar en X-Forwarded-For
    trusted_proxy_hops: int = Field(default=2, ge=0)  # saltos de proxy desde la derecha de X-Forwarded-For; 0 = modo antiguo
    mcp_call_timeout_s: float = 15.0  # D30
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_project: str = "docs-agent"
    # USD por millón de tokens: precios públicos de gpt-4.1-mini y text-embedding-3-small (`pricing.py`).
    price_chat_input_per_mtok: float = 0.40
    price_chat_output_per_mtok: float = 1.60
    price_embedding_per_mtok: float = 0.02

    @property
    def generation_model(self) -> str:
        """Modelo de chat del grafo: `chat_model` en la nube, `ollama_model` con Ollama."""
        return self.ollama_model if self.llm_provider == "ollama" else self.chat_model


@lru_cache
def get_settings() -> Settings:
    return Settings()
