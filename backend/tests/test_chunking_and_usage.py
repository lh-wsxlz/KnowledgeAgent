import unittest

from app.config import settings
from app.services.ai_client import _record_usage, empty_usage
from app.services.chunking import split_text


class ChunkingTests(unittest.TestCase):
    def test_short_blocks_are_packed_without_breaking_structure(self) -> None:
        text = "标题\n\n这是标题对应的一段话。"

        chunks = split_text(text)

        self.assertEqual(chunks, [text])

    def test_long_block_falls_back_to_sentences(self) -> None:
        sentence = "这是一个用于测试分块的完整句子。"
        text = sentence * (settings.CHUNK_SIZE // len(sentence) + 2)

        chunks = split_text(text)

        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= settings.CHUNK_SIZE for chunk in chunks))
        self.assertTrue(all(chunk.endswith("。") for chunk in chunks))


class UsageTests(unittest.TestCase):
    def test_usage_is_accumulated_across_calls(self) -> None:
        usage = empty_usage()

        _record_usage(
            usage,
            {"usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14}},
        )
        _record_usage(
            usage,
            {"usage": {"prompt_tokens": 6, "completion_tokens": 3, "total_tokens": 9}},
        )

        self.assertEqual(
            usage,
            {
                "prompt_tokens": 16,
                "completion_tokens": 7,
                "total_tokens": 23,
                "calls": 2,
            },
        )


if __name__ == "__main__":
    unittest.main()
