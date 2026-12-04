"""Offline contract tests for the Windows LLM context budget."""

from dataclasses import FrozenInstanceError
import unittest

from viya_cron.windows_llm.token_capacity.context_budget import ContextBudget


class ContextBudgetTests(unittest.TestCase):
    def test_available_tokens_subtracts_all_costs_and_clamps_at_zero(self) -> None:
        cases = ((1024, 343), (681, 0), (680, 0))
        for context_window, expected in cases:
            with self.subTest(context_window=context_window):
                budget = ContextBudget(
                    context_window=context_window,
                    system_tokens=100,
                    question_tokens=80,
                    reserved_output_tokens=400,
                    runtime_overhead_tokens=64,
                    safety_margin=37,
                )

                self.assertEqual(budget.available_tokens, expected)

    def test_zero_budget_has_no_available_tokens(self) -> None:
        budget = ContextBudget(0, 0, 0, 0, 0, 0)

        self.assertEqual(budget.available_tokens, 0)

    def test_fields_are_read_only(self) -> None:
        budget = ContextBudget(0, 0, 0, 0, 0, 0)

        with self.assertRaises(FrozenInstanceError):
            setattr(budget, "context_window", 1)
