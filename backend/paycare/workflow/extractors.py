"""Which ChatClient to use for a document. Injectable so tests can supply a test-only client."""

from __future__ import annotations

from collections.abc import Callable

from paycare.config import get_settings
from paycare.docintel.llm import ChatClient, OpenAICompatibleClient

# (method: "text" | "vision", document sha256) -> ChatClient
ClientFactory = Callable[[str, str], ChatClient]


def default_factory(method: str, sha256: str) -> ChatClient:
    s = get_settings()
    model = (s.extract_vision_model if method == "vision" else s.extract_text_model) or s.extract_vision_model
    return OpenAICompatibleClient(s.llm_key, model, s.llm_url, provider=s.llm_provider_name)


_factory: ClientFactory = default_factory


def get_factory() -> ClientFactory:
    return _factory


def set_factory(factory: ClientFactory | None) -> None:
    global _factory
    _factory = factory or default_factory


def configured_model(method: str) -> str:
    s = get_settings()
    return (s.extract_vision_model if method == "vision" else s.extract_text_model) or s.extract_vision_model
