from backend.services.groq_client import GroqClient
from backend.utils.config import Settings


def test_groq_is_the_only_configured_llm():
    settings = Settings()

    assert settings.groq_base_url == "https://api.groq.com/openai/v1"
    assert settings.groq_model


def test_llm_client_uses_groq_defaults():
    client = GroqClient()

    assert client.provider == "groq"
    assert client.base_url == "https://api.groq.com/openai/v1"
    assert client.model
