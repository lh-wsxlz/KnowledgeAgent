import unittest
from datetime import datetime
from types import SimpleNamespace

from app.api.assistant import _message_out, _prepare_agent_input


class AgentMessageTests(unittest.TestCase):
    def test_long_ingest_request_uses_source_message(self) -> None:
        content = "请帮我整理以下知识：" + "数据库知识。" * 300

        instruction, source = _prepare_agent_input(content)

        self.assertEqual(instruction, "请帮我整理以下知识")
        self.assertTrue(source)
        self.assertNotIn("请帮我整理以下知识", source)

    def test_long_non_ingest_request_stays_inline(self) -> None:
        content = "请总结这段材料。" + "材料。" * 500

        instruction, source = _prepare_agent_input(content)

        self.assertEqual(instruction, content)
        self.assertIsNone(source)

    def test_message_uses_current_action_state(self) -> None:
        now = datetime(2026, 11, 25, 12, 0, 0)
        message = SimpleNamespace(
            id=11,
            role="assistant",
            content="准备删除类型。",
            citations=None,
            extra={
                "kind": "agent",
                "result_type": "pending_action",
                "action": {"id": 7, "status": "pending_confirmation"},
            },
            created_at=now,
        )
        action = SimpleNamespace(
            id=7,
            session_id=3,
            action_type="delete_type",
            payload={"type_id": 3},
            summary="删除类型",
            status="completed",
            result={"deleted": True},
            error=None,
            created_at=now,
            executed_at=now,
        )

        output = _message_out(message, {action.id: action})

        self.assertEqual(output.extra["action"]["status"], "completed")
        self.assertEqual(output.extra["action"]["result"], {"deleted": True})
        self.assertEqual(
            message.extra["action"]["status"],
            "pending_confirmation",
        )


if __name__ == "__main__":
    unittest.main()
