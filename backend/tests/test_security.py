import unittest

from jwt.exceptions import InvalidTokenError

from app.schemas.users import UserOut
from app.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


class SecurityTests(unittest.TestCase):
    def test_password_roundtrip(self) -> None:
        password_hash = hash_password("correct-password")
        self.assertTrue(verify_password("correct-password", password_hash))
        self.assertFalse(verify_password("wrong-password", password_hash))

    def test_access_and_refresh_tokens_are_not_interchangeable(self) -> None:
        access_token = create_access_token(42)
        refresh_token = create_refresh_token(42)
        self.assertEqual(decode_token(access_token, "access"), 42)
        self.assertEqual(decode_token(refresh_token, "refresh"), 42)
        with self.assertRaises(InvalidTokenError):
            decode_token(access_token, "refresh")

    def test_response_model_never_contains_password(self) -> None:
        self.assertNotIn("password", UserOut.model_fields)
        self.assertNotIn("password_hash", UserOut.model_fields)


if __name__ == "__main__":
    unittest.main()
