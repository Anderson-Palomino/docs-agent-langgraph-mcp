"""Selector del modelo que genera (clasificador + respuesta): `LLM_PROVIDER` = cloud | ollama. Sin Ollama real."""

from types import SimpleNamespace

import pydantic
import pytest

from docs_agent.config import Settings
from tests.fakes import FakeOpenAI


def test_default_provider_is_cloud():
    s = Settings(_env_file=None)
    assert s.llm_provider == "cloud"
    assert s.generation_model == "gpt-4.1-mini"
    assert (s.ollama_model, s.ollama_base_url) == ("qwen2.5:7b", "http://localhost:11434")
    assert (s.ollama_timeout_s, s.ollama_context_length) == (300, 8192)


def test_ollama_generation_model():
    s = Settings(_env_file=None, llm_provider="ollama", ollama_model="llama3.2:3b")
    assert s.generation_model == "llama3.2:3b"


def test_invalid_provider_rejected(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "foo")
    with pytest.raises(pydantic.ValidationError):
        Settings(_env_file=None)


def test_make_ollama_client_config():
    from docs_agent.llm import make_ollama_client

    c = make_ollama_client(Settings(_env_file=None, llm_provider="ollama"))
    assert str(c.base_url) == "http://localhost:11434/v1/"
    assert c.api_key == "ollama"
    assert c.max_retries == 0
    assert c.timeout == 300


def test_make_ollama_client_trailing_slash():
    from docs_agent.llm import make_ollama_client

    c = make_ollama_client(Settings(_env_file=None, ollama_base_url="http://h:1/"))
    assert str(c.base_url) == "http://h:1/v1/"


def test_make_chat_client_cloud_uses_make_openai(monkeypatch):
    from docs_agent import api

    sentinel = object()
    seen = []
    monkeypatch.setattr(api, "make_openai", lambda wrapper=None: seen.append(wrapper) or sentinel)
    assert api.make_chat_client(Settings(_env_file=None), "w") is sentinel
    assert seen == ["w"]


def test_make_chat_client_ollama_applies_wrapper():
    from docs_agent import api

    wrapped = []
    client = api.make_chat_client(Settings(_env_file=None, llm_provider="ollama"), lambda c: wrapped.append(c) or "W")
    assert client == "W"
    assert str(wrapped[0].base_url) == "http://localhost:11434/v1/"


def test_get_openai_default_is_cloud_client(monkeypatch):
    from docs_agent import api

    monkeypatch.setattr(api, "get_settings", lambda: Settings(_env_file=None, openai_api_key="sk-test"))
    client = api.get_openai(SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())))
    assert str(client.base_url) == "https://api.openai.com/v1/"
    assert client.timeout == 30 and client.max_retries == 2


@pytest.mark.anyio
async def test_graph_uses_generation_model():
    from docs_agent.agent.graph import AgentDeps, build_graph
    from tests.agent.test_graph import FakeTools

    fake = FakeOpenAI()
    deps = AgentDeps(
        openai=fake,
        tools=FakeTools(),
        settings=Settings(_env_file=None, llm_provider="ollama", ollama_model="llama3.2:3b", chat_model="m"),
        check_budget=lambda: None,
    )
    await build_graph(deps).ainvoke({"question": "How do I declare a body?"})
    models = [c["model"] for c in fake.calls if "messages" in c]
    assert models == ["llama3.2:3b", "llama3.2:3b"]


def test_warm_up_calls_chat_once():
    from docs_agent.llm import warm_up

    calls = []
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: calls.append(kw)))
    )
    warm_up(client, "llama3.2:3b")
    assert len(calls) == 1
    assert calls[0]["model"] == "llama3.2:3b" and calls[0]["max_tokens"] == 1
