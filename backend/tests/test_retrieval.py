import unittest

from app.services.retrieval import cosine_similarity


class RetrievalTests(unittest.TestCase):
    def test_identical_vectors_have_full_similarity(self) -> None:
        self.assertAlmostEqual(
            cosine_similarity([1.0, 2.0], [1.0, 2.0]),
            1.0,
        )

    def test_zero_vector_has_no_similarity(self) -> None:
        self.assertEqual(cosine_similarity([0.0, 0.0], [1.0, 2.0]), 0.0)


if __name__ == "__main__":
    unittest.main()
