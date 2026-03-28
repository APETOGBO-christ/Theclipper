from pydantic_ai.models.openai import OpenAIModel

from src import ai
from src.config import Config, set_config_override


def _make_config() -> Config:
    config = Config()
    config.openai_api_key = None
    config.openai_base_url = None
    config.google_api_key = None
    config.anthropic_api_key = None
    config.ollama_base_url = None
    config.ollama_api_key = None
    return config


def test_openai_provider_allows_custom_base_url_without_api_key():
    config = _make_config()
    config.llm = "openai:gpt-4.1-mini"
    config.openai_base_url = "http://host.docker.internal:11434/v1"
    set_config_override(config)

    try:
        assert ai._get_missing_llm_key_error(config.llm) is None
    finally:
        set_config_override(None)


def test_build_agent_model_wraps_ollama_in_openai_compatible_model():
    config = _make_config()
    config.llm = "ollama:llama3.2:3b"
    config.ollama_base_url = "http://ollama:11434/v1"
    set_config_override(config)

    try:
        model = ai._build_agent_model(config.llm)
        assert isinstance(model, OpenAIModel)
        assert model.model_name == "llama3.2:3b"
        assert model.base_url == "http://ollama:11434/v1/"
    finally:
        set_config_override(None)


def test_ollama_provider_rejects_localhost_from_inside_container(monkeypatch):
    config = _make_config()
    config.llm = "ollama:llama3.2:3b"
    config.ollama_base_url = "http://localhost:11434/v1"
    set_config_override(config)
    monkeypatch.setattr(ai, "_is_running_in_container", lambda: True)

    try:
        error = ai._get_missing_llm_key_error(config.llm)
        assert error is not None
        assert "http://ollama:11434/v1" in error
        assert "host.docker.internal" in error
    finally:
        set_config_override(None)
