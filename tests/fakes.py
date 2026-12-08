"""Dobles de prueba compartidos: ningún test llama a la API real de OpenAI."""

import hashlib
import math
import random
import re
from types import SimpleNamespace

import httpx
import openai

EMBEDDING_DIM = 1536


class FakeOpenAI:
    def __init__(
        self,
        parsed=None,
        fail: bool = False,
        fail_chat: bool = False,
        is_fastapi: bool = True,
        language: str = "en",
        search_query: str | None = None,
        judge_claims: list | None = None,
        judge_refusal: bool = False,
    ) -> None:
        self.calls: list[dict] = []
        self.parsed = parsed
        self.is_fastapi = is_fastapi  # respuesta del clasificador (`Classification`)
        self.language = language
        self.search_query = search_query  # traducción que devuelve el clasificador (D40)
        self.judge_claims = judge_claims  # [(texto, apoyada)]; por defecto una afirmación apoyada
        self.judge_refusal = judge_refusal  # el juez rechaza: `parsed=None` con `refusal`
        self.fail = fail
        self.fail_chat = fail_chat  # falla solo en chat con un OpenAIError que NO es APIError
        self.embeddings = SimpleNamespace(create=self._create_embeddings)
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse_chat))

    @staticmethod
    def vector_for(text: str) -> list[float]:
        """Vector determinista de 1536 floats, normalizado, derivado del hash del texto."""
        seed = int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")
        rng = random.Random(seed)
        raw = [rng.uniform(-1.0, 1.0) for _ in range(EMBEDDING_DIM)]
        norm = math.sqrt(sum(x * x for x in raw))
        return [x / norm for x in raw]

    def _raise_if_failing(self) -> None:
        if self.fail:
            request = httpx.Request("POST", "https://api.openai.com/v1/x")
            raise openai.APIError("boom", request=request, body=None)

    def _create_embeddings(self, model: str, input: list[str]):
        self._raise_if_failing()
        self.calls.append({"model": model, "input": list(input)})
        data = [SimpleNamespace(embedding=self.vector_for(t)) for t in input]
        tokens = sum(len(t.split()) or 1 for t in input)
        return SimpleNamespace(data=data, usage=SimpleNamespace(total_tokens=tokens))

    def _parse_chat(self, model, messages, response_format, temperature=None):
        self._raise_if_failing()
        if self.fail_chat:
            raise openai.OpenAIError("could not parse response content as the length limit was reached")
        self.calls.append({"model": model, "messages": messages, "temperature": temperature})
        from docs_agent.agent.classify import Classification
        from docs_agent.evaluation.judge import Claim, _JudgeOutput

        usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20)
        if response_format is _JudgeOutput and self.judge_refusal:
            message = SimpleNamespace(parsed=None, refusal="refused")
            return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)
        if response_format is _JudgeOutput:
            pairs = self.judge_claims if self.judge_claims is not None else [("claim", True)]
            parsed = _JudgeOutput(claims=[Claim(text=t, supported=ok) for t, ok in pairs], reason="fake")
        elif response_format is Classification:
            parsed = Classification(
                is_fastapi=self.is_fastapi, language=self.language, reason="fake", search_query=self.search_query
            )
        else:
            parsed = self.parsed
        if parsed is None:  # por defecto cita la primera URL que aparezca en los mensajes
            text = " ".join(m["content"] for m in messages)
            match = re.search(r"URL: (\S+)", text)
            parsed = response_format(answer="fake answer", citations=[match.group(1)] if match else [])
        message = SimpleNamespace(parsed=parsed, refusal=None)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message)],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
        )


class RaisingParseOpenAI:
    """Cliente cuyo `chat.completions.parse` levanta `exc` (p. ej. JSON mal formado de un modelo local)."""

    def __init__(self, exc: BaseException) -> None:
        self.exc = exc
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    def _parse(self, **_):
        raise self.exc


def invalid_json_error():
    """Un `pydantic.ValidationError` real, como el que levanta el SDK al validar un JSON roto."""
    import pydantic

    from docs_agent.agent.classify import Classification

    try:
        Classification.model_validate_json("{")
    except pydantic.ValidationError as exc:
        return exc
    raise AssertionError("unreachable")
