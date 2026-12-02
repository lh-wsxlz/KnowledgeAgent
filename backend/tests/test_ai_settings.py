import unittest

from app.config import Settings


class EmbeddingSettingsTests(unittest.TestCase):
    def test_embedding_provider_falls_back_to_chat_provider(self) -> None:
        settings = Settings(
            _env_file=None,
            OPENAI_BASE_URL="https://chat.example/v1",
            OPENAI_API_KEY="chat-key",
            OPENAI_EMBEDDING_BASE_URL="",
            OPENAI_EMBEDDING_API_KEY="",
        )

        self.assertEqual(
            settings.embedding_base_url,
            "https://chat.example/v1",
        )
        self.assertEqual(settings.embedding_api_key, "chat-key")

    def test_embedding_provider_can_use_separate_credentials(self) -> None:
        settings = Settings(
            _env_file=None,
            OPENAI_BASE_URL="https://chat.example/v1",
            OPENAI_API_KEY="chat-key",
            OPENAI_EMBEDDING_BASE_URL="https://embed.example/v1",
            OPENAI_EMBEDDING_API_KEY="embed-key",
        )

        self.assertEqual(
            settings.embedding_base_url,
            "https://embed.example/v1",
        )
        self.assertEqual(settings.embedding_api_key, "embed-key")
