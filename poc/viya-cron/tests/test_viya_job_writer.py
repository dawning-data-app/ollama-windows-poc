"""Offline tests for verified answer writes through the CAS Gateway."""

import json
import unittest
from unittest.mock import Mock

from pandas import DataFrame, concat
from swat import CAS, SASDataFrame
from swat.cas.results import CASResults

from viya_cron.integration.table.gateway import Gateway
from viya_cron.viya_job.writer import (
    AnswerSourceRef,
    VerifiedAnswer,
    Writer,
    WriterReadbackError,
    WriterWriteError,
)


def successful_result(**values: object) -> CASResults:
    result = CASResults(values)
    result.severity = 0
    return result


class ViyaJobWriterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.session = Mock(spec=CAS)
        self.writer = Writer(Gateway(self.session))
        self.sources = (
            AnswerSourceRef("租用資料", "Events", "005"),
            AnswerSourceRef("Other", "Rentals", 5),
            AnswerSourceRef("Other", "Rentals", 0),
        )
        self.expected_answer_text = ' 已核對「場地」\n第二行有引號："確認"'
        self.answer = VerifiedAnswer("Q2", self.expected_answer_text + " \t\n", self.sources)
        self.source_rows = [
            {"caslib": "租用資料", "table_name": "Events", "row_id": "005"},
            {"caslib": "Other", "table_name": "Rentals", "row_id": 5},
            {"caslib": "Other", "table_name": "Rentals", "row_id": 0},
        ]
        self.readback = SASDataFrame(
            {
                "question_id": ["Q2"],
                "answer_text": [self.expected_answer_text],
                "sources_json": [json.dumps(self.source_rows, ensure_ascii=False)],
            },
            dtype="str",
            index=[25],
        )
        self.session.upload.return_value = successful_result(casTable=object())
        self.session.retrieve.return_value = successful_result(Fetch=self.readback)

    def test_uploads_one_row_and_confirms_it_through_the_same_session(self) -> None:
        self.assertIsNone(self.writer.write(self.answer, caslib="TEST", table_name="answer_tmp"))

        self.assertEqual([call[0] for call in self.session.mock_calls], ["upload", "retrieve"])
        upload = self.session.upload.call_args
        self.assertEqual(
            upload.kwargs["casout"],
            {"caslib": "TEST", "name": "answer_tmp", "replace": False, "promote": False},
        )
        frame = upload.args[0]
        self.assertEqual(frame.columns.tolist(), ["question_id", "answer_text", "sources_json"])
        self.assertEqual(frame.dtypes.tolist(), [object, object, object])
        self.assertEqual(len(frame), 1)
        question_id, answer_text, sources_json = frame.iloc[0]
        self.assertEqual(question_id, "Q2")
        self.assertEqual(answer_text, self.expected_answer_text)
        self.assertEqual(json.loads(sources_json), self.source_rows)
        self.assertIn("租用資料", sources_json)
        self.session.retrieve.assert_called_once_with(
            "table.fetch", table={"name": "answer_tmp", "caslib": "TEST"},
            index=False, to=2**63 - 2,
        )

    def test_rejects_invalid_answers_before_contacting_cas(self) -> None:
        invalid_answers = (
            VerifiedAnswer("Q1", "回答", ()),
            VerifiedAnswer(" ", "回答", self.sources),
            VerifiedAnswer("Q1", "回答", (AnswerSourceRef("Source", "Events", float("nan")),)),
        )
        for answer in invalid_answers:
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                self.writer.write(answer, caslib="TEST", table_name="answer_tmp")
        self.assertEqual(self.session.mock_calls, [])

    def test_rejects_missing_blank_and_boolean_row_ids(self) -> None:
        for row_id in ("", " ", None, True):
            with self.subTest(row_id=row_id), self.assertRaises(ValueError):
                AnswerSourceRef("Source", "Events", row_id)

    def test_write_failure_preserves_cause_and_skips_readback(self) -> None:
        cause = OSError("upload disconnected")
        self.session.upload.side_effect = cause

        with self.assertRaises(WriterWriteError) as error:
            self.writer.write(self.answer, caslib="TEST", table_name="answer_tmp")

        self.assertIs(error.exception.__cause__, cause)
        self.assertEqual([call[0] for call in self.session.mock_calls], ["upload"])

    def test_readback_failure_preserves_cause_without_retry(self) -> None:
        cause = OSError("fetch disconnected")
        self.session.retrieve.side_effect = cause

        with self.assertRaises(WriterReadbackError) as error:
            self.writer.write(self.answer, caslib="TEST", table_name="answer_tmp")

        self.assertIs(error.exception.__cause__, cause)
        self.assertEqual([call[0] for call in self.session.mock_calls], ["upload", "retrieve"])

    def test_rejects_unexpected_readback(self) -> None:
        frames: dict[str, DataFrame] = {
            "column name": self.readback.rename(columns={"answer_text": "answer"}),
            "column order": self.readback[["answer_text", "question_id", "sources_json"]],
            "empty": self.readback.iloc[:0],
            "extra row": concat([self.readback, self.readback]),
            "missing leading space": self.readback.assign(answer_text=self.expected_answer_text.lstrip()),
            "unexpected trailing whitespace": self.readback.assign(answer_text=self.answer.answer_text),
            "changed sources": self.readback.assign(sources_json="[]"),
            "changed JSON whitespace": self.readback.assign(sources_json=self.readback["sources_json"] + " "),
        }
        for mismatch, frame in frames.items():
            with self.subTest(mismatch=mismatch):
                self.session.reset_mock()
                self.session.retrieve.return_value = successful_result(Fetch=frame)
                with self.assertRaisesRegex(WriterReadbackError, "did not match"):
                    self.writer.write(self.answer, caslib="TEST", table_name="answer_tmp")
                self.assertEqual(
                    [call[0] for call in self.session.mock_calls], ["upload", "retrieve"]
                )
