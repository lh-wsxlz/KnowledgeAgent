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

    def test_tool_registry_separates_risk_levels(self) -> None:
        self.assertFalse(assistant.READ_ONLY_TOOLS & assistant.DANGEROUS_TOOLS)
        self.assertFalse(assistant.WRITE_TOOLS & assistant.DANGEROUS_TOOLS)
        self.assertIn("delete_type", assistant.DANGEROUS_TOOLS)
        self.assertIn("search_knowledge", assistant.READ_ONLY_TOOLS)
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
