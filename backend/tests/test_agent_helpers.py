import unittest
from datetime import datetime
from types import SimpleNamespace

from app.api.assistant import _message_out


class AgentMessageTests(unittest.TestCase):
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
