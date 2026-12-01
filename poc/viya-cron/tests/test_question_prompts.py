"""Offline contract tests for the Viya Job question catalog."""

import unittest

from viya_cron.viya_job.question_prompts import QUESTION_PROMPTS, QuestionPrompt


class QuestionPromptTests(unittest.TestCase):
    def test_catalog_contains_six_questions_in_id_order(self) -> None:
        self.assertIsInstance(QUESTION_PROMPTS, tuple)
        self.assertEqual(
            tuple(question.question_id for question in QUESTION_PROMPTS),
            ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6"),
        )
        for question in QUESTION_PROMPTS:
            with self.subTest(question_id=question.question_id):
                self.assertIsInstance(question, QuestionPrompt)
                self.assertTrue(question.text.strip())

    def test_q1_uses_the_january_request_from_the_https_example(self) -> None:
        self.assertEqual(
            QUESTION_PROMPTS[0].text,
            "限定 2026 年 1 月，查詢 2026Energy演唱會 的廠商、活動類型與租用起訖日。",
        )

    def test_q2_preserves_the_july_to_august_scope_and_duration_request(self) -> None:
        self.assertEqual(
            QUESTION_PROMPTS[1].text,
            "限定 2026 年 7–8 月，查詢 2026台北羽球公開賽 的廠商，列出各段租期、各段天數和合計天數。",
        )
