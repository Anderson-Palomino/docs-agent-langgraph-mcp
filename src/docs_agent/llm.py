"""Modelo que genera con Ollama (D42): cliente por la interfaz compatible con OpenAI y calentamiento.

El selector `make_chat_client` vive en `api.py`, junto a `make_openai`, para que la nube siga siendo exactamente el
cliente de siempre.
"""

from collections.abc import Callable

from openai import OpenAI

from docs_agent.config import Settings

OLLAMA_API_KEY = "ollama"  # Ollama la exige en el cliente pero la ignora


def make_ollama_client(settings: Settings, wrapper: Callable[[OpenAI], OpenAI] | None = None) -> OpenAI:
    """Cliente OpenAI apuntado a `<OLLAMA_BASE_URL>/v1`, con el timeout por llamada y sin reintentos."""
    client = OpenAI(
        base_url=f"{settings.ollama_base_url.rstrip('/')}/v1",
        api_key=OLLAMA_API_KEY,
        timeout=settings.ollama_timeout_s,
        max_retries=0,
    )
    return wrapper(client) if wrapper else client


def warm_up(client, model: str) -> None:
    """Una llamada mínima para que Ollama cargue el modelo en memoria fuera del cronómetro."""
    client.chat.completions.create(
        model=model, messages=[{"role": "user", "content": "ok"}], max_tokens=1, temperature=0
    )


class StructuredOutputError(Exception):
    """El modelo devolvió algo que no valida contra el esquema pedido (JSON mal formado o campos de más/menos).

    No hereda de `openai.OpenAIError` a propósito: en `/ask` un `ValidationError` ya salía como 500 y así sigue (D42).
    """

    def __init__(self, node: str, cause: str) -> None:
        super().__init__(f"{node}:{cause}")
        self.node = node
        self.cause = cause


def parse_or_raise(client, node: str, logger, **kwargs):
    """`client.chat.completions.parse(**kwargs)`; un `pydantic.ValidationError` se registra y sale como
    `StructuredOutputError(node, ...)`. Los demás errores (incluidos los de OpenAI) pasan tal cual."""
    import pydantic

    try:
        return client.chat.completions.parse(**kwargs)
    except pydantic.ValidationError as exc:
        logger.warning("structured output invalid in %s (model %s): %s", node, kwargs.get("model"), type(exc).__name__)
        raise StructuredOutputError(node, type(exc).__name__) from exc
