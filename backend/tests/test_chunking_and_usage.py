import unittest

from app.config import settings
from app.services.ai_client import _record_usage, _stream_delta, empty_usage
from app.services.chunking import build_chunk_sample, split_text
from app.services.knowledge_pipeline import _review_points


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

    def test_qa_strategy_keeps_question_with_answer(self) -> None:
        text = "问：MySQL 的 MVCC 是什么？\n答：MVCC 通过版本链提供一致性读。"

        chunks = split_text(text, "qa")

        self.assertEqual(chunks, [text])

    def test_qa_strategy_packs_complete_question_answer_pairs(self) -> None:
        text = (
            "问：什么是 MVCC？\n答：通过版本链提供一致性读。\n"
            "问：什么是回表？\n答：二级索引查到主键后再次访问聚簇索引。"
        )

        chunks = split_text(text, "qa")

        self.assertEqual(len(chunks), 1)
        self.assertIn("什么是 MVCC", chunks[0])
        self.assertIn("通过版本链", chunks[0])
        self.assertIn("什么是回表", chunks[0])
        self.assertIn("再次访问聚簇索引", chunks[0])
        self.assertTrue(all(len(chunk) <= settings.CHUNK_SIZE for chunk in chunks))

    def test_heading_strategy_keeps_heading_with_first_paragraph(self) -> None:
        text = "# MySQL 索引\n\n索引用于加速数据定位。\n\n## 最左前缀\n\n联合索引遵循最左前缀。"

        chunks = split_text(text, "heading_article")

        self.assertEqual(len(chunks), 1)
        self.assertIn("# MySQL 索引\n\n索引用于加速数据定位。", chunks[0])
        self.assertIn("## 最左前缀\n\n联合索引遵循最左前缀。", chunks[0])

    def test_title_only_sections_are_not_sent_to_review(self) -> None:
        text = "# 有正文\n\n这是一段有效内容。\n\n## 只有标题"

        chunks = split_text(text, "heading_article")

        self.assertEqual(len(chunks), 1)
        self.assertNotIn("只有标题", chunks[0])

    def test_many_short_sections_are_packed_instead_of_one_chunk_each(self) -> None:
        text = "\n\n".join(
            f"### {index}. 知识点 {index}\n\n这是第 {index} 个知识点的完整说明。"
            for index in range(1, 25)
        )

        chunks = split_text(text, "heading_article")

        self.assertLessEqual(len(chunks), 3)
        self.assertTrue(all(len(chunk) <= settings.CHUNK_SIZE for chunk in chunks))
        self.assertTrue(all("###" in chunk and "完整说明" in chunk for chunk in chunks))

    def test_chunk_sample_is_bounded(self) -> None:
        text = ("# 标题\n\n" + "正文。" * 2000)

        sample = build_chunk_sample(text, 1200)

        self.assertLessEqual(len(sample), 1200)
        self.assertIn("# 标题", sample)

    def test_one_chunk_can_produce_multiple_titled_points(self) -> None:
        result = {
            "points": [
                {"title": "MVCC 是什么", "content": "版本链实现一致性读。"},
                {"title": "MVCC 的作用", "content": "减少读写之间的阻塞。"},
            ]
        }

        points = _review_points(result, "原始文本块", "MySQL")

        self.assertEqual(
            [point["title"] for point in points],
            ["MVCC 是什么", "MVCC 的作用"],
        )
        self.assertTrue(all(point["content"] != "原始文本块" for point in points))

    def test_multiple_points_do_not_share_a_document_title(self) -> None:
        result = {
            "points": [
                {"content": "第一条知识。"},
                {"content": "第二条知识。"},
            ]
        }

        points = _review_points(result, "原始文本块", "整篇文档标题")

        self.assertEqual(
            [point["title"] for point in points],
            ["第一条知识。", "第二条知识。"],
        )

    def test_placeholder_and_title_only_points_are_removed(self) -> None:
        result = {
            "points": [
                {
                    "title": "AI 应用题",
                    "content": "原文仅提供标题，正文为空，暂无可整理内容。",
                },
                {"title": "RAG 分块策略", "content": "### 6. RAG 分块策略"},
                {"title": "MVCC", "content": "MVCC 使用版本链实现一致性读。"},
            ]
        }

        points = _review_points(result, "原始文本块", "")

        self.assertEqual([point["title"] for point in points], ["MVCC"])


class UsageTests(unittest.TestCase):
    def test_empty_stream_choices_are_ignored(self) -> None:
        self.assertEqual(_stream_delta({"choices": []}), "")

    def test_stream_usage_chunk_has_no_text(self) -> None:
        self.assertEqual(
            _stream_delta(
                {
                    "choices": [],
                    "usage": {"total_tokens": 12},
                }
            ),
            "",
        )

    def test_stream_content_is_extracted(self) -> None:
        self.assertEqual(
            _stream_delta(
                {
                    "choices": [
                        {"delta": {"content": "回答片段"}}
                    ]
                }
            ),
            "回答片段",
        )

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
