import unittest
from unittest.mock import AsyncMock, patch

from app.api import assistant
from app.services.knowledge_pipeline import _resolve_type_action


class AgentRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_graph_can_plan_then_finish(self) -> None:
        plans = [
            {"tool": "list_types", "args": {}, "done": False},
            {"tool": "finish", "args": {}, "reply": "类型已读取", "done": True},
        ]

        with (
            patch.object(
                assistant,
                "chat_json",
                new=AsyncMock(side_effect=plans),
            ),
            patch.object(
                assistant,
                "_execute_agent_tool",
                new=AsyncMock(return_value=("类型已读取", {"result_type": "types"})),
            ) as execute,
        ):
            state = await assistant.agent_graph.ainvoke(
                {
                    "content": "查看类型",
                    "observations": [],
                    "db": object(),
                    "user": object(),
                    "session": object(),
                }
            )

        self.assertEqual(state["steps"], 2)
        self.assertEqual(state["last_reply"], "类型已读取")
        execute.assert_awaited_once()

    async def test_context_tool_ends_loop_without_extra_planning(self) -> None:
        with (
            patch.object(
                assistant,
                "chat_json",
                new=AsyncMock(
                    return_value={
                        "tool": "search_knowledge",
                        "args": {"query": "MVCC"},
                        "done": False,
                    }
                ),
            ) as plan,
            patch.object(
                assistant,
                "_execute_agent_tool",
                new=AsyncMock(
                    return_value=(
                        "已检索到 1 条知识。",
                        {
                            "result_type": "knowledge_context",
                            "query": "MVCC",
                            "context": "MVCC 使用版本链实现一致性读。",
                        },
                    )
                ),
            ),
        ):
            state = await assistant.agent_graph.ainvoke(
                {
                    "content": "什么是 MVCC",
                    "observations": [],
                    "db": object(),
                    "user": object(),
                    "session": object(),
                }
            )

        self.assertEqual(state["steps"], 1)
        self.assertEqual(
            state["last_extra"]["result_type"],
            "knowledge_context",
        )
        plan.assert_awaited_once()

    async def test_search_tool_only_returns_context(self) -> None:
        item = type(
            "Item",
            (),
            {"id": 11, "title": "MVCC", "content": "版本链"},
        )()

        async def retrieve(_user_id, _query, *, limit, result_meta):
            self.assertEqual(limit, 4)
            result_meta.update(
                {
                    "mode": "embedding",
                    "embedding_error": None,
                    "vector_count": 1,
                }
            )
            return [item]

        with (
            patch.object(
                assistant,
                "_retrieve_knowledge",
                new=AsyncMock(side_effect=retrieve),
            ),
            patch.object(
                assistant,
                "_knowledge_context",
                new=AsyncMock(return_value="[知识#11] 版本链"),
            ),
            patch.object(assistant, "chat_text", new=AsyncMock()) as answer,
        ):
            reply, extra = await assistant._execute_agent_tool(
                object(),
                type("User", (), {"id": 1})(),
                object(),
                "search_knowledge",
                {"query": "MVCC"},
            )

        answer.assert_not_awaited()
        self.assertEqual(reply, "已检索到 1 条知识。")
        self.assertEqual(extra["result_type"], "knowledge_context")
        self.assertEqual(extra["citations"][0]["id"], 11)

    async def test_status_callback_receives_real_graph_stages(self) -> None:
        stages: list[str] = []

        async def status_callback(data: dict) -> None:
            stages.append(data["stage"])

        with patch.object(
            assistant,
            "chat_json",
            new=AsyncMock(
                return_value={
                    "tool": "finish",
                    "args": {},
                    "reply": "完成",
                    "done": True,
                }
            ),
        ):
            await assistant.agent_graph.ainvoke(
                {
                    "content": "你好",
                    "observations": [],
                    "db": object(),
                    "user": object(),
                    "session": object(),
                    "status_callback": status_callback,
                }
            )

        self.assertEqual(stages, ["planning", "planned"])

    async def test_context_state_is_completed_into_answer(self) -> None:
        state = {
            "steps": 1,
            "tool": "search_knowledge",
            "last_extra": {
                "result_type": "knowledge_context",
                "query": "MVCC",
                "context": "[知识#11] 版本链",
                "citations": [{"id": 11, "title": "MVCC"}],
                "retrieval": {"mode": "embedding"},
            },
        }

        with patch.object(
            assistant,
            "chat_text",
            new=AsyncMock(return_value="MVCC 使用版本链实现一致性读。[知识#11]"),
        ):
            reply, extra = await assistant._complete_agent_answer(state)

        self.assertIn("[知识#11]", reply)
        self.assertEqual(extra["result_type"], "answer")
        self.assertNotIn("context", extra)

    async def test_quiz_question_tool_returns_structured_question(self) -> None:
        question = type(
            "Question",
            (),
            {
                "id": 21,
                "question_type": "mcq",
                "question": "MVCC 的核心机制是什么？",
                "options": ["A. 版本链", "B. 表锁"],
                "hint": "关注一致性读",
                "difficulty": "medium",
            },
        )()

        with patch.object(
            assistant,
            "_generate_question",
            new=AsyncMock(return_value=question),
        ):
            reply, extra = await assistant._execute_agent_tool(
                object(),
                type("User", (), {"id": 1})(),
                type("Session", (), {"id": 2})(),
                "generate_quiz_question",
                {},
            )

        self.assertIn("练习题", reply)
        self.assertEqual(extra["result_type"], "quiz_question")
        self.assertEqual(extra["question_id"], 21)
        self.assertEqual(extra["options"][0], "A. 版本链")

    async def test_quiz_answer_tool_scores_pending_question(self) -> None:
        question = type(
            "Question",
            (),
            {"id": 21, "session_id": 2},
        )()
        result = type(
            "AnswerResult",
            (),
            {
                "attempt_id": 31,
                "score": 100,
                "is_correct": True,
                "feedback": "回答正确。",
                "correct_answer": "A",
            },
        )()
        db = type("DB", (), {"commit": AsyncMock()})()

        with (
            patch.object(
                assistant,
                "_owned_question",
                new=AsyncMock(return_value=question),
            ),
            patch.object(
                assistant,
                "_score_quiz_answer",
                new=AsyncMock(return_value=result),
            ),
        ):
            reply, extra = await assistant._execute_agent_tool(
                db,
                type("User", (), {"id": 1})(),
                type("Session", (), {"id": 2})(),
                "submit_quiz_answer",
                {"question_id": 21, "answer": "A"},
            )

        db.commit.assert_awaited_once()
        self.assertIn("100", reply)
        self.assertEqual(extra["result_type"], "quiz_answer")
        self.assertTrue(extra["is_correct"])

    def test_tool_registry_separates_risk_levels(self) -> None:
        self.assertFalse(assistant.READ_ONLY_TOOLS & assistant.DANGEROUS_TOOLS)
        self.assertFalse(assistant.WRITE_TOOLS & assistant.DANGEROUS_TOOLS)
        self.assertIn("delete_type", assistant.DANGEROUS_TOOLS)
        self.assertIn("search_knowledge", assistant.READ_ONLY_TOOLS)
        self.assertIn("generate_quiz_question", assistant.WRITE_TOOLS)
        self.assertIn("submit_quiz_answer", assistant.WRITE_TOOLS)
        self.assertNotIn("inspect_type", assistant.READ_ONLY_TOOLS)
        self.assertNotIn("move_type", assistant.DANGEROUS_TOOLS)

    async def test_type_action_create_uses_flat_name(self) -> None:
        result = await _resolve_type_action(
            1,
            {"action": "create", "name": "MySQL / 索引", "confidence": 0.8},
        )

        self.assertIsNone(result["type_id"])
        self.assertEqual(result["suggested_name"], "MySQL 索引")
        self.assertEqual(result["confidence"], 0.8)

    async def test_missing_type_confidence_stays_unknown(self) -> None:
        result = await _resolve_type_action(
            1,
            {"action": "create", "name": "MySQL 索引"},
        )

        self.assertIsNone(result["confidence"])

    async def test_zero_type_confidence_is_treated_as_unknown(self) -> None:
        result = await _resolve_type_action(
            1,
            {"action": "create", "name": "MySQL 索引", "confidence": 0},
        )

        self.assertIsNone(result["confidence"])


if __name__ == "__main__":
    unittest.main()
