"""Exercise Viya Job batch publication using HTTP and CAS session doubles."""

from datetime import UTC, datetime, timedelta, timezone
import json
from types import SimpleNamespace
import unittest

import httpx
from pandas import DataFrame
from pandas.testing import assert_frame_equal
import swat
from swat.cas.results import CASResults

from viya_cron.integration.config.models import Config
from viya_cron.integration.connection.factory import Factory
from viya_cron.integration.table.gateway import Gateway
from viya_cron.viya_job.batch_runner import BatchWriteError, QuestionAnswer, QuestionFailure, ResultRow, run_batch
from viya_cron.viya_job.cas_batch_writer import CASBatchWriter
from viya_cron.viya_job.config import WindowsLLMClientConfig
from viya_cron.viya_job.windows_llm_client import WindowsLLMClient


_QUESTIONS = ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6")
_CONCLUSION = " 繁體中文結論。\n保留換行。 \t"
_CASLIB = "Test"
_TARGET = "BatchResult"


def cas_result(severity: int = 0, **values: object) -> CASResults:
    result = CASResults(values)
    result.severity = severity
    result.status = "synthetic rejection" if severity else ""
    return result


class CASDouble:
    def __init__(self, failure: str = "") -> None:
        self.failure = failure
        self.events: list[str] = []
        self.sessions: list[SessionDouble] = []
        self.uploads: list[tuple[DataFrame, dict[str, object]]] = []
        self.globals: dict[str, DataFrame] = {}
        self.competing_batch = DataFrame({"owner": ["another job"]})
        self.partial_ids: list[str] = []
        self.options_on_open: list[int] = []
        self.promotions: list[dict[str, object]] = []

    def connect(self, *args: object, **kwargs: object) -> "SessionDouble":
        label = ("A", "B")[len(self.sessions)]
        self.events.append(f"{label}.open")
        self.options_on_open.append(swat.get_option("cas.connection_retries"))
        if label == "B" and self.failure == "open_B":
            raise OSError("synthetic connection failure")
        session = SessionDouble(self, label)
        self.sessions.append(session)
        return session


class SessionDouble:
    def __init__(self, server: CASDouble, label: str) -> None:
        self.server = server
        self.label = label
        self.staged: dict[str, DataFrame] = {}
        self.promotion_response = None

    def upload(self, data: DataFrame, *, casout: dict[str, object]) -> CASResults:
        self.server.events.append(f"{self.label}.upload")
        self.server.uploads.append((data.copy(), casout))
        name = casout["name"]
        if self.server.failure in ("upload", "upload_and_cleanup"):
            partial = data.iloc[:4].copy()
            self.staged[name] = partial
            self.server.partial_ids = partial["question_id"].tolist()
            return cas_result(2)
        self.staged[name] = data.copy()
        return cas_result(casTable=object())

    def invoke(self, action: str, **kwargs: object) -> None:
        if action != "table.promote":
            raise AssertionError(f"Unexpected invoke {action}")
        self.server.events.append(f"{self.label}.promote")
        self.server.promotions.append(kwargs)
        target = kwargs["target"]
        severity, status_code, status = 0, 0, ""
        if self.server.failure == "name_race":
            self.server.globals[target] = self.server.competing_batch
            severity, status_code = 2, 1
            status = f"The target table {target} of the promotion already exists."
        else:
            self.server.globals[target] = self.staged.pop(kwargs["name"])
            if self.server.failure == "lost_promote_reply":
                raise OSError("synthetic response lost after publication")
        self.promotion_response = SimpleNamespace(
            disposition=SimpleNamespace(severity=severity, status_code=status_code, status=status),
            messages=[],
        )

    def __iter__(self):
        yield self.promotion_response

    def retrieve(self, action: str, **kwargs: object) -> CASResults:
        failure = self.server.failure
        if action == "table.tableExists":
            self.server.events.append(f"{self.label}.scope")
            if failure == "missing_scope":
                return cas_result()
            if failure == "unexpected_error":
                raise AssertionError("unexpected program error")
            if kwargs["name"] in self.staged or (self.label == "B" and failure == "local_scope"):
                return cas_result(exists=1)
            return cas_result(exists=2 if kwargs["name"] in self.server.globals else 0)
        if action == "table.fetch":
            self.server.events.append(f"{self.label}.read")
            name = kwargs["table"]["name"]
            if name in self.staged:
                data = self.staged[name]
                if failure == "stage_mismatch":
                    data = data.assign(conclusion="不同的內容")
                if failure == "bad_fetch":
                    return cas_result(Fetch="not a data frame")
            else:
                data = self.server.globals[name]
                if failure == "global_mismatch":
                    data = data.iloc[:-1]
                if failure == "missing_timezone":
                    data = data.assign(written_at=data["written_at"].map(
                        lambda value: datetime.fromisoformat(value).replace(tzinfo=None).isoformat()
                    ))
                else:
                    data = data.assign(written_at=data["written_at"].map(
                        lambda value: datetime.fromisoformat(value).astimezone(
                            timezone(timedelta(hours=8)),
                        ).isoformat()
                    ))
            return cas_result(Fetch=data.iloc[::-1].copy())
        if action == "session.endsession":
            self.server.events.append(f"{self.label}.end")
            if failure == "upload_and_cleanup":
                return cas_result(2)
            self.staged.clear()
            return cas_result()
        raise AssertionError(f"Unexpected retrieve {action}")

    def close(self) -> None:
        self.server.events.append(f"{self.label}.close")
        if self.server.failure == f"close_{self.label}":
            raise OSError("synthetic cleanup failure")


class CASBatchPublishTests(unittest.TestCase):
    def setUp(self) -> None:
        option = "cas.connection_retries"
        self.addCleanup(swat.set_option, option, swat.get_option(option))
        swat.set_option(option, 3)

    def provider(self, server: CASDouble):
        return Factory(server.connect, input_root=".").create(
            Config("https://cas.example.test:55232", "password", "test-user", "test-ca.pem"),
            "synthetic-password",
        )

    def run_job(self, server: CASDouble, *, invalid: tuple[str, ...] = ()):
        def answer(request: httpx.Request) -> httpx.Response:
            self.assertEqual((request.method, request.url.path), ("POST", "/v1/answers"))
            question = json.loads(request.content)["question_id"]
            server.events.append(question)
            return httpx.Response(200, json={
                "question_id": question,
                "conclusion": "" if question in invalid else _CONCLUSION,
                "answer_state": "Indeterminate" if question == "Q4" else "Answered",
            })

        with httpx.Client(transport=httpx.MockTransport(answer), trust_env=False) as http_client:
            config = WindowsLLMClientConfig("https://windows.example.test", "synthetic-token")
            client = WindowsLLMClient(config, http_client=http_client)
            writer = CASBatchWriter(self.provider(server), caslib=_CASLIB, table_name=_TARGET)
            summary = run_batch(client, writer)
        self.assertEqual(tuple(question.question_id for question in summary.questions), _QUESTIONS)
        self.assertEqual(swat.get_option("cas.connection_retries"), 3)
        return summary

    def test_publishes_only_valid_rows_and_confirms_the_global_table_after_a_closes(self) -> None:
        for invalid in ((), ("Q2",)):
            with self.subTest(invalid=invalid):
                server = CASDouble()
                started = datetime.now(UTC)
                summary = self.run_job(server, invalid=invalid)
                self.assertEqual(summary.delivery_status, "accepted")
                if invalid:
                    self.assertIsInstance(summary.questions[1], QuestionFailure)
                self.assertEqual(server.events, [
                    *_QUESTIONS,
                    "A.open", "A.scope", "A.upload", "A.read", "A.promote", "A.end", "A.close",
                    "B.open", "B.scope", "B.read", "B.end", "B.close",
                ])
                self.assertEqual(server.options_on_open, [1, 1])
                (frame, casout), = server.uploads
                table = casout["name"]
                self.assertNotEqual(table.casefold(), _TARGET.casefold())
                self.assertEqual(casout, {
                    "name": table, "caslib": _CASLIB, "replace": False, "promote": False,
                })
                self.assertEqual(server.promotions, [{
                    "name": table, "caslib": _CASLIB, "target": _TARGET, "targetLib": _CASLIB, "drop": True,
                }])
                self.assertEqual(len(frame), len(_QUESTIONS) - len(invalid))
                (timestamp,) = frame["written_at"].unique()
                written_at = datetime.fromisoformat(timestamp)
                self.assertIs(written_at.tzinfo, UTC)
                self.assertLessEqual(started, written_at)
                self.assertLessEqual(written_at, datetime.now(UTC))
                expected = []
                for answer in summary.questions:
                    if isinstance(answer, QuestionAnswer):
                        self.assertEqual(answer.conclusion, _CONCLUSION)
                        state = "無法判定" if answer.question_id == "Q4" else "已作答"
                        expected.append((answer.question_id, _CONCLUSION.rstrip(), state, timestamp))
                assert_frame_equal(server.globals[_TARGET], DataFrame(expected, columns=[
                    "question_id", "conclusion", "answer_state", "written_at",
                ], dtype=object))

    def test_fifth_row_failure_leaves_no_table_visible_from_a_new_session(self) -> None:
        server = CASDouble("upload")
        summary = self.run_job(server)

        self.assertEqual(summary.delivery_status, "failed")
        self.assertEqual(server.partial_ids, list(_QUESTIONS[:4]))
        self.assertEqual(len(server.uploads), 1)
        self.assertEqual(server.promotions, [])
        self.assertEqual(server.events[-2:], ["A.end", "A.close"])
        (writer_session,) = server.sessions
        self.assertEqual(writer_session.staged, {})
        with self.provider(server).connect() as observer:
            self.assertIsNot(observer, writer_session)
            self.assertFalse(Gateway(observer).exists(_TARGET, caslib=_CASLIB))

    def test_failures_before_promote_open_only_the_write_session(self) -> None:
        for failure in ("stage_mismatch", "missing_scope", "bad_fetch", "existing_target"):
            with self.subTest(failure=failure):
                server = CASDouble(failure)
                if failure == "existing_target":
                    server.globals[_TARGET] = server.competing_batch

                self.assertEqual(self.run_job(server).delivery_status, "failed")

                self.assertEqual(len(server.sessions), 1)
                self.assertEqual(server.promotions, [])
                self.assertEqual(server.events[-2:], ["A.end", "A.close"])
                self.assertEqual(server.sessions[0].staged, {})
                if failure == "existing_target":
                    self.assertEqual(server.uploads, [])
                    self.assertIs(server.globals[_TARGET], server.competing_batch)
                else:
                    self.assertEqual(server.globals, {})

    def test_failure_at_or_after_promote_preserves_the_target(self) -> None:
        failures = {
            "name_race": False, "lost_promote_reply": False, "close_A": False,
            "open_B": True, "local_scope": True, "global_mismatch": True,
            "missing_timezone": True, "close_B": True,
        }
        for failure, attempts_b in failures.items():
            with self.subTest(failure=failure):
                server = CASDouble(failure)

                self.assertEqual(self.run_job(server).delivery_status, "failed")

                self.assertEqual(len(server.promotions), 1)
                self.assertIn(_TARGET, server.globals)
                self.assertIn("A.close", server.events)
                self.assertEqual("B.open" in server.events, attempts_b)
                if attempts_b:
                    self.assertLess(server.events.index("A.close"), server.events.index("B.open"))
                if len(server.sessions) == 2:
                    self.assertEqual(server.events[-2:], ["B.end", "B.close"])
                if failure == "name_race":
                    self.assertIs(server.globals[_TARGET], server.competing_batch)

    def test_all_invalid_answers_skip_cas(self) -> None:
        server = CASDouble()
        self.assertEqual(self.run_job(server, invalid=_QUESTIONS).delivery_status, "skipped")
        self.assertEqual(server.events, list(_QUESTIONS))
        self.assertEqual(server.uploads, [])

    def test_cleanup_note_stays_with_the_publish_error(self) -> None:
        server = CASDouble("upload_and_cleanup")
        writer = CASBatchWriter(self.provider(server), caslib=_CASLIB, table_name=_TARGET)
        row = ResultRow("Q1", _CONCLUSION, "已作答", datetime.now(UTC))

        with self.assertRaises(BatchWriteError) as failure:
            writer.write_batch((row,))

        self.assertEqual(failure.exception.__cause__.__notes__, ["Unable to clean up CAS session"])
        self.assertEqual(server.events[-2:], ["A.end", "A.close"])
        self.assertEqual(swat.get_option("cas.connection_retries"), 3)

    def test_unexpected_errors_propagate_and_restore_the_swat_option(self) -> None:
        server = CASDouble("unexpected_error")
        with self.assertRaisesRegex(AssertionError, "unexpected program error"):
            self.run_job(server)
        self.assertEqual(server.events[-2:], ["A.end", "A.close"])
        self.assertEqual(swat.get_option("cas.connection_retries"), 3)
