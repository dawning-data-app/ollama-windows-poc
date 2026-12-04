"""Offline contract tests for the Windows LLM token capacity policy."""

import unittest

from viya_cron.windows_llm.token_capacity.policy import (
    TokenCapacityDecision,
    TokenCapacityPolicy,
)


class TokenCapacityPolicyTests(unittest.TestCase):
    def test_compares_remaining_tokens_with_request_size(self) -> None:
        cases = (
            (101, 100, TokenCapacityDecision.FITS),
            (100, 100, TokenCapacityDecision.FITS),
            (0, 0, TokenCapacityDecision.FITS),
            (99, 100, TokenCapacityDecision.DOES_NOT_FIT),
            (0, 1, TokenCapacityDecision.DOES_NOT_FIT),
        )
        for remaining, required, expected in cases:
            with self.subTest(remaining=remaining, required=required):
                decision = TokenCapacityPolicy.evaluate(
                    remaining_tokens=remaining, required_tokens=required
                )
                self.assertIs(decision, expected)

    def test_enum_values_express_the_capacity_decision(self) -> None:
        self.assertEqual(TokenCapacityDecision.FITS.value, "fits")
        self.assertEqual(TokenCapacityDecision.DOES_NOT_FIT.value, "does_not_fit")

    def test_rejects_non_integer_counts_in_either_parameter(self) -> None:
        for parameter in ("remaining_tokens", "required_tokens"):
            for value in (None, False, True, 1.0, "1"):
                with self.subTest(parameter=parameter, value=value):
                    counts = {"remaining_tokens": 1, "required_tokens": 1}
                    counts[parameter] = value
                    with self.assertRaisesRegex(TypeError, parameter):
                        TokenCapacityPolicy.evaluate(**counts)

    def test_rejects_negative_counts_in_either_parameter(self) -> None:
        for parameter in ("remaining_tokens", "required_tokens"):
            with self.subTest(parameter=parameter):
                counts = {"remaining_tokens": 1, "required_tokens": 1}
                counts[parameter] = -1
                with self.assertRaisesRegex(ValueError, parameter):
                    TokenCapacityPolicy.evaluate(**counts)
