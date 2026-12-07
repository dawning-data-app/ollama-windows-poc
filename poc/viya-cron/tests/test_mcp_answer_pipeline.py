"""Exercise the Python answer pipeline through real loopback MCP transport."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
import socket
from threading import Event, Thread, current_thread
from types import SimpleNamespace
from typing import TypedDict
import unittest
from unittest.mock import Mock, patch

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP
from pandas import DataFrame, Timestamp
from starlette.middleware.base import BaseHTTPMiddleware
import uvicorn

from viya_cron.integration.config.models import Config
from viya_cron.integration.connection.factory import Factory
from viya_cron.windows_llm.answer_pipeline import (
    AnswerPipeline,
    ArenaCoverageAnswer,
    AnswerReason,
    AnswerResult,
    AnswerSource,
    AnswerStatus,
    CoverageAnswer,
    RentalAnswer,
)
from viya_cron.windows_llm.presentation.mcp_server import create_server
from viya_cron.windows_llm.mcp_table_probe import MCPTableProbe
from viya_cron.windows_llm.questions.q1.handler import Q1Handler
from viya_cron.windows_llm.questions.q2.handler import Q2Handler
from viya_cron.windows_llm.questions.q3.handler import Q3Handler
from viya_cron.windows_llm.questions.q4.handler import Q4Handler
from viya_cron.windows_llm.questions.q5.handler import Q5Handler
from viya_cron.windows_llm.questions.q6.handler import Q6Handler

from viya_cron.windows_llm.searcher import Searcher
from viya_cron.windows_llm.table_probe import ARENA_MONTH_TABLES, ARENA_RENTAL_COLUMNS, POC_SOURCE_MONTHS

from test_question_handlers import rental


_EVENT = "2026Energy演唱會"
_TOKEN = "synthetic-test-token"
_SOURCE = AnswerSource("approved", "events")
_ALTERNATE_TABLE = "events_alt"
_CONCERT_A = "2026許富凱 台北小巨蛋演唱會"
_CONCERT_B = "八三夭沒有翅膀的人世界巡迴演唱會"
_ROW = {
    "event": _EVENT,
    "vendor": "Example Music",
    "event_type": "Concert",
    "rental_start": "2026-01-05",
    "rental_end": "2026-01-11",
    "row_id": "event-001",
}


def _reference_rows():
    badminton = "2026台北羽球公開賽"
    rows = [
        dict(_ROW, source_month="2026-01"),
        rental("july-a", 7, 1, 5), rental("july-b", 7, 13, 16), rental("july-c", 7, 17, 20),
        rental("july-open", 7, 25, 31, event=badminton, vendor="中華民國羽球協會"),
        rental("august-open", 8, 1, 3, event=badminton, vendor="中華民國羽球協會"),
        rental("august-a", 8, 7, 10, event=_CONCERT_A),
        rental("august-b", 8, 9, 12, event=_CONCERT_B),
    ]
    extra_days = (
        range(1, 5), range(1, 6), range(1, 6), range(1, 6), range(1, 6),
        range(1, 6), (1, 2), (20, 21, 22), range(1, 7), range(1, 9),
    )
    for month, days in enumerate(extra_days, start=1):
        rows.extend(rental(f"extra-{month}-{day}", month, day, day) for day in days)
    for row, event_type in zip(rows, ["娛樂"] * 33 + ["集會"] * 11 + ["體育"] * 9 + ["藝文"] * 3, strict=True):
        row["event_type"] = event_type
    return rows


def _raw_month(rows):
    return DataFrame([
        {
            "廠商": row["vendor"],
            "租用起始日": int(row["rental_start"].replace("-", "")),
            "租用結束日": row["rental_end"].replace("-", ""),
            "活動名稱": row["event"],
            "活動類型": row["event_type"],
        }
        for row in rows
    ], columns=ARENA_RENTAL_COLUMNS)


class _FetchResult(dict):
    severity = 0


class _LegacyResult(TypedDict):
    caslib: str
    table_name: str
    matched_rows: list[dict[str, object]]


class _CurrentResult(_LegacyResult):
    columns: list[str]


class MCPAnswerPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.frame = DataFrame([_ROW])
        self.alternate_row = dict(_ROW, vendor="Alternate Music", row_id="event-alt", note="alternate table")
        self.sessions = []
        self.session_activity: list[tuple[int, str, Thread]] = []
        self.second_session_opened = Event()
        self.requests = []
        self.read_error = False
        self.arena_tables = {}
        self.arena_calls = []
        self.arena_failure = None
        self.fetch_started = Event()
        self.release_fetch = Event()
        self.release_fetch.set()
        self.addCleanup(self.release_fetch.set)
        config = Config.create({
            "VIYA_CAS_URL": "https://cas.example.invalid",
            "VIYA_CAS_AUTH": "password",
            "VIYA_CAS_USER": "synthetic-user",
            "CAS_CLIENT_SSL_CA_LIST": "security/pems/synthetic.pem",
        })
        self.provider = Factory(self._new_session, input_root=Path.cwd()).create(
            config, "synthetic-password"
        )

    def _new_session(self, *args, **kwargs) -> Mock:
        session = Mock(spec=["retrieve", "close"])
        self.sessions.append(session)
        session_number = len(self.sessions)

        def record_retrieve(action: str, **options: object) -> object:
            self.session_activity.append((session_number, action, current_thread()))
            return self._retrieve(action, **options)

        session.retrieve.side_effect = record_retrieve
        session.close.side_effect = lambda: self.session_activity.append((session_number, "close", current_thread()))
        self.session_activity.append((session_number, "open", current_thread()))
        if session_number == 2:
            self.second_session_opened.set()
        return session

    def _retrieve(self, action: str, **options: object) -> object:
        if action == "session.endsession":
            return SimpleNamespace(severity=0)
        table = options.get("table", options)
        if table["name"] in ARENA_MONTH_TABLES.values():
            self.assertEqual(table["caslib"], "approved")
            name = table["name"]
            self.arena_calls.append((action, name))
            if (action, name) == self.arena_failure:
                raise RuntimeError("Synthetic arena CAS failure.")
            if action == "table.tableExists":
                return _FetchResult(exists=int(name in self.arena_tables))
            frame = self.arena_tables[name]
            if action == "simple.numRows":
                return _FetchResult(numrows=0)
            if action == "table.columnInfo":
                return _FetchResult(ColumnInfo=DataFrame({"Column": frame.columns}))
            self.assertEqual(action, "table.fetch")
            return _FetchResult() if frame.empty else _FetchResult(Fetch=frame)
        self.assertEqual(action, "table.fetch")
        self.assertEqual(table["caslib"], "approved")
        self.assertIn(table["name"], ("events", _ALTERNATE_TABLE))
        self.fetch_started.set()
        if not self.release_fetch.wait(5) or self.read_error:
            raise RuntimeError("Synthetic CAS read failure.")
        frame = self.frame if table["name"] == "events" else DataFrame([self.alternate_row])
        return _FetchResult(Fetch=frame)

    def _production_server(self, port: int) -> FastMCP:
        return create_server(
            self.provider, caslib="approved", token=_TOKEN, port=port,
        )

    def _legacy_search_fixture(self, port: int) -> FastMCP:
        server = FastMCP("Legacy Q1 fixture", port=port, stateless_http=True, json_response=True)
        searcher = Searcher(columns=("event",))

        @server.tool()
        def search_cas_table(keyword: str, table_name: str) -> _CurrentResult:
            frame = searcher.search(self.frame, keyword)
            return {
                "caslib": "approved", "table_name": table_name, "columns": frame.columns.tolist(),
                "matched_rows": json.loads(frame.to_json(orient="records", date_format="iso")),
            }

        return server

    @asynccontextmanager
    async def _serve(self, factory):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            app = factory(port).streamable_http_app()

            async def record_method(request, call_next):
                if request.method == "POST":
                    self.requests.append(await request.json())
                return await call_next(request)

            app.add_middleware(BaseHTTPMiddleware, dispatch=record_method)
            server = uvicorn.Server(uvicorn.Config(
                app, access_log=False, log_level="error", timeout_graceful_shutdown=3,
            ))
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(5):
                    while not server.started:
                        if task.done():
                            task.result()
                            self.fail("The loopback server exited before becoming ready.")
                        await asyncio.sleep(0.01)
                yield f"http://127.0.0.1:{port}/mcp"
            finally:
                server.should_exit = True
                await asyncio.wait_for(task, 5)

    @staticmethod
    def _pipeline(
        url: str, *, token: str = _TOKEN, timeout: float = 5, caslib: str = "approved"
    ) -> AnswerPipeline:
        probe = MCPTableProbe(
            url=url, token=token, caslib="approved", table_name="events", timeout=timeout,
        )
        return AnswerPipeline(Q1Handler(probe, caslib=caslib, table_name="events"))

    def _assert_reads(self, count: int) -> None:
        calls = [request for request in self.requests if request["method"] == "tools/call"]
        self.assertEqual([call["params"] for call in calls], [
            {"name": "search_cas_table", "arguments": {"keyword": _EVENT, "table_name": "events"}},
        ] * count)

    async def test_reads_two_named_tables_without_a_fixed_probe_table(self) -> None:
        async with self._serve(self._production_server) as url:
            probe = MCPTableProbe(url=url, token=_TOKEN, caslib="approved")
            for table_name, row in (("events", _ROW), (_ALTERNATE_TABLE, self.alternate_row)):
                with self.subTest(table_name=table_name):
                    result = await asyncio.to_thread(probe.read_table, caslib="approved", table_name=table_name)
                    self.assertEqual((result.caslib, result.table_name), ("approved", table_name))
                    self.assertEqual(result.rows.to_dict("records"), [row])

        calls = [request["params"] for request in self.requests if request["method"] == "tools/call"]
        self.assertEqual(calls, [
            {"name": "read_cas_table", "arguments": {"table_name": table_name}}
            for table_name in ("events", _ALTERNATE_TABLE)
        ])
        for session, table_name in zip(self.sessions, ("events", _ALTERNATE_TABLE), strict=True):
            fetch, end = session.retrieve.call_args_list
            self.assertEqual(fetch.args, ("table.fetch",))
            self.assertEqual(fetch.kwargs["table"], {"caslib": "approved", "name": table_name})
            self.assertEqual(end.args, ("session.endsession",))
            session.close.assert_called_once_with()

    async def test_named_tools_reject_a_response_for_a_different_table(self) -> None:
        probe = MCPTableProbe(url="http://127.0.0.1:8766/mcp", token=_TOKEN, caslib="approved")
        with patch.object(probe, "_call", return_value={
            "table_name": _ALTERNATE_TABLE, "columns": [], "rows": [],
        }):
            with self.assertRaisesRegex(ValueError, "MCP response must identify the requested CAS table"):
                await asyncio.to_thread(probe.read_table, caslib="approved", table_name="events")
        with patch.object(probe, "_call", return_value={
            "table_name": _ALTERNATE_TABLE, "exists": True,
        }):
            with self.assertRaisesRegex(ValueError, "MCP response must identify the requested CAS table"):
                await asyncio.to_thread(probe.read_arena_month, "2026-07")

    async def test_answers_with_original_dates_and_row_source_at_month_boundaries(self) -> None:
        async with self._serve(self._legacy_search_fixture) as url:
            pipeline = self._pipeline(url)
            for start, end in (("2025-12-31", "2026-01-01"), ("2026-01-31", "2026-02-01")):
                with self.subTest(start=start, end=end):
                    self.frame = DataFrame([
                        dict(_ROW, rental_start=start, rental_end=end),
                        dict(_ROW, event=f"{_EVENT}加演", rental_start="unusable"),
                    ])
                    self.assertEqual(await asyncio.to_thread(pipeline.run, "Q1"), AnswerResult(
                        "Q1", AnswerStatus.ANSWERED, RentalAnswer("Example Music", "Concert", start, end),
                        AnswerSource("approved", "events", "event-001"),
                    ))
        self._assert_reads(2)

    async def test_legacy_single_table_assembly_still_answers_q2_through_q6(self) -> None:
        self.frame = DataFrame(_reference_rows())

        async with self._serve(self._production_server) as url:
            probe = MCPTableProbe(url=url, token=_TOKEN, caslib="approved", table_name="events")
            args = {"caslib": "approved", "table_name": "events"}
            pipeline = AnswerPipeline(
                Q1Handler(probe, **args),
                q2_handler=Q2Handler(probe, **args), q3_handler=Q3Handler(probe, **args),
                q4_handler=Q4Handler(probe, **args), q5_handler=Q5Handler(probe, **args),
                q6_handler=Q6Handler(probe, **args),
            )
            q2, q3, q4, q5, q6 = [
                await asyncio.to_thread(pipeline.run, f"Q{number}") for number in range(2, 7)
            ]

        self.assertEqual(q2.answer.vendors, ("中華民國羽球協會",))
        self.assertEqual([segment.days for segment in q2.answer.segments], [7, 3])
        self.assertEqual(q2.answer.total_days, 10)
        self.assertEqual(q3.answer.by_type, {"娛樂": 33, "集會": 11, "體育": 9, "藝文": 3})
        self.assertEqual((q3.answer.total_rows, q3.answer.peak_months, q3.answer.peak_count), (56, ("2026-10",), 8))
        self.assertEqual([(day.date, day.count) for day in q4.answer.dates], [("2026-08-09", 2), ("2026-08-10", 2)])
        for day in q4.answer.dates:
            self.assertEqual([record.event for record in day.records], [_CONCERT_A, _CONCERT_B])
        self.assertEqual([(gap.start, gap.end) for gap in q5.answer.ranges], [
            ("2026-07-06", "2026-07-12"), ("2026-07-21", "2026-07-24"),
        ])
        self.assertEqual((q5.answer.total_days, q5.answer.rental_availability), (11, "unknown"))
        self.assertEqual(q6, AnswerResult(
            "Q6", AnswerStatus.INDETERMINATE, CoverageAnswer("2026-01", "2026-10", None), _SOURCE,
            AnswerReason.INSUFFICIENT_COVERAGE,
        ))
        calls = [request["params"] for request in self.requests if request["method"] == "tools/call"]
        self.assertEqual(calls, [{"name": "read_cas_table", "arguments": {"table_name": "events"}}] * 5)
        self.assertEqual(len(self.sessions), 5)
        for session in self.sessions:
            self.assertEqual([call.args[0] for call in session.retrieve.call_args_list], [
                "table.fetch", "session.endsession",
            ])
            session.close.assert_called_once_with()

    def _monthly_pipeline(self, url):
        probe = MCPTableProbe(url=url, token=_TOKEN, caslib="approved")
        return AnswerPipeline(
            Q1Handler(probe, caslib="approved", table_name="events"),
            q2_handler=Q2Handler(probe, caslib="approved"), q3_handler=Q3Handler(probe, caslib="approved"),
            q4_handler=Q4Handler(probe, caslib="approved"), q5_handler=Q5Handler(probe, caslib="approved"),
            q6_handler=Q6Handler(probe, caslib="approved"),
        )

    async def test_reads_only_the_months_required_for_each_answer(self) -> None:
        rows = _reference_rows()
        self.arena_tables = {
            ARENA_MONTH_TABLES[month]: _raw_month(row for row in rows if row["source_month"] == month)
            for month in POC_SOURCE_MONTHS
        }
        async with self._serve(self._production_server) as url:
            pipeline = self._monthly_pipeline(url)
            results = []
            for number, months in enumerate((
                ("2026-07", "2026-08"), POC_SOURCE_MONTHS, ("2026-08",), ("2026-07",), (),
            ), start=2):
                self.arena_calls.clear()
                result = await asyncio.to_thread(pipeline.run, f"Q{number}")
                results.append(result)
                expected = (
                    [(action, ARENA_MONTH_TABLES[month])
                     for month in months for action in ("table.tableExists", "table.fetch")]
                    if months else [("table.tableExists", name) for name in ARENA_MONTH_TABLES.values()]
                )
                self.assertEqual(self.arena_calls, expected)
                wire = [request["params"] for request in self.requests if request["method"] == "tools/call"]
                self.assertEqual(wire[-len(expected):], [
                    {
                        "name": "cas_table_exists" if action == "table.tableExists" else "read_cas_table",
                        "arguments": {"table_name": table},
                    }
                    for action, table in expected
                ])
                self.assertEqual(
                    tuple(item.table_name for item in result.sources),
                    tuple(ARENA_MONTH_TABLES[month] for month in (months or POC_SOURCE_MONTHS)),
                )

        q2, q3, q4, q5, q6 = results
        self.assertEqual(q2.answer.vendors, ("中華民國羽球協會",))
        self.assertEqual([segment.days for segment in q2.answer.segments], [7, 3])
        self.assertEqual(q2.answer.total_days, 10)
        self.assertEqual(
            [(item.source.table_name, item.row_position) for item in q2.evidence.row_sources],
            [("TAIPEI_ARENA_202607", 4), ("TAIPEI_ARENA_202608", 1)],
        )
        self.assertEqual(q3.answer.by_type, {"娛樂": 33, "集會": 11, "體育": 9, "藝文": 3})
        self.assertEqual((q3.answer.total_rows, q3.answer.peak_months, q3.answer.peak_count), (56, ("2026-10",), 8))
        self.assertEqual(len(q3.evidence.row_sources), 56)
        self.assertEqual(q3.sources[0].table_name, "TAIPEI_ARENA_202601_V2_UTF8_BOM")
        self.assertEqual([(day.date, day.count) for day in q4.answer.dates], [("2026-08-09", 2), ("2026-08-10", 2)])
        self.assertEqual([row.event for row in q4.answer.dates[0].records], [_CONCERT_A, _CONCERT_B])
        self.assertEqual([(gap.start, gap.end) for gap in q5.answer.ranges], [
            ("2026-07-06", "2026-07-12"), ("2026-07-21", "2026-07-24"),
        ])
        self.assertEqual((q5.answer.total_days, q5.answer.rental_availability), (11, "unknown"))
        self.assertEqual(q6.reason, AnswerReason.INSUFFICIENT_COVERAGE)
        self.assertEqual(q6.answer, ArenaCoverageAnswer("2026-01", "2026-10", None, available_months=POC_SOURCE_MONTHS))

    async def test_monthly_answer_distinguishes_missing_denied_invalid_and_empty(self) -> None:
        july = ARENA_MONTH_TABLES["2026-07"]
        august = ARENA_MONTH_TABLES["2026-08"]
        self.arena_tables[july] = _raw_month([_reference_rows()[4]])
        async with self._serve(self._production_server) as url:
            pipeline = self._monthly_pipeline(url)
            missing = await asyncio.to_thread(pipeline.run, "Q2")
            self.assertEqual(missing.reason, AnswerReason.SOURCE_MISSING)
            self.assertEqual(missing.source, AnswerSource("approved", august))
            self.assertIsNone(missing.answer)
            self.assertIsNone(missing.evidence)

            for failure in ("table.tableExists", "table.fetch"):
                self.arena_tables[august] = _raw_month([])
                self.arena_failure = (failure, august)
                result = await asyncio.to_thread(pipeline.run, "Q2")
                self.assertEqual((result.reason, result.source), (AnswerReason.QUERY_FAILED, missing.source))
                self.assertIsNone(result.answer)
            self.arena_failure = None

            self.arena_tables[august] = _raw_month([]).drop(columns="廠商")
            invalid = await asyncio.to_thread(pipeline.run, "Q2")
            self.assertEqual(invalid.reason, AnswerReason.INVALID_SOURCE_DATA)
            self.assertIsNone(invalid.answer)
            self.arena_tables[august] = _raw_month([])
            empty = await asyncio.to_thread(pipeline.run, "Q2")
            self.assertEqual((empty.status, empty.answer.total_days), (AnswerStatus.ANSWERED, 7))
            self.assertEqual(len(empty.sources), 2)

    async def test_coverage_preserves_gaps_and_reads_november_only_when_present(self) -> None:
        january = ARENA_MONTH_TABLES["2026-01"]
        november = ARENA_MONTH_TABLES["2026-11"]
        async with self._serve(self._production_server) as url:
            pipeline = self._monthly_pipeline(url)
            empty = await asyncio.to_thread(pipeline.run, "Q6")
            self.assertEqual(empty.answer, ArenaCoverageAnswer(None, None, None))
            self.assertEqual(empty.reason, AnswerReason.INSUFFICIENT_COVERAGE)
            self.assertFalse(any(action == "table.fetch" for action, _ in self.arena_calls))
            self.arena_failure = ("table.tableExists", january)
            failed = await asyncio.to_thread(pipeline.run, "Q6")
            self.assertEqual(failed.reason, AnswerReason.QUERY_FAILED)
            self.assertIsNone(failed.answer)
            self.arena_failure = None

            self.arena_tables[january] = _raw_month([])
            for day, has_records in ((13, False), (15, True)):
                self.arena_calls.clear()
                self.arena_tables[november] = _raw_month([rental("nov", 11, day, day)])
                covered = await asyncio.to_thread(pipeline.run, "Q6")
                self.assertEqual(covered.status, AnswerStatus.ANSWERED)
                self.assertEqual(covered.answer, ArenaCoverageAnswer(
                    "2026-01", "2026-11", has_records, available_months=("2026-01", "2026-11"),
                ))
                self.assertEqual([name for action, name in self.arena_calls if action == "table.fetch"], [november])

    async def test_full_read_distinguishes_missing_columns_from_query_failure(self) -> None:
        async with self._serve(self._production_server) as url:
            probe = MCPTableProbe(url=url, token=_TOKEN, caslib="approved", table_name="events")
            handler = Q6Handler(probe, caslib="approved", table_name="events")
            self.assertEqual(await asyncio.to_thread(handler.handle), AnswerResult(
                "Q6", AnswerStatus.INDETERMINATE, source=_SOURCE, reason=AnswerReason.INVALID_SOURCE_DATA,
            ))
            self.read_error = True
            self.assertEqual(await asyncio.to_thread(handler.handle), AnswerResult(
                "Q6", AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED,
            ))
        self.assertEqual(len(self.sessions), 2)
        for session in self.sessions:
            session.close.assert_called_once_with()

    async def test_no_match_with_complete_columns_and_invalid_when_empty_columns_lack_vendor(self) -> None:
        async with self._serve(self._legacy_search_fixture) as url:
            pipeline = self._pipeline(url)
            self.frame = DataFrame([dict(_ROW, event="Different event")])
            self.assertEqual(await asyncio.to_thread(pipeline.run, "Q1"), AnswerResult(
                "Q1", AnswerStatus.NO_MATCH, source=_SOURCE,
            ))
            self.frame = self.frame.drop(columns="vendor")
            self.assertEqual(await asyncio.to_thread(pipeline.run, "Q1"), AnswerResult(
                "Q1", AnswerStatus.INDETERMINATE, source=_SOURCE,
                reason=AnswerReason.INVALID_SOURCE_DATA,
            ))
        self._assert_reads(2)

    async def test_matching_event_outside_january_returns_no_match(self) -> None:
        self.frame = DataFrame([dict(_ROW, rental_start="2026-02-01", rental_end="2026-02-02")])
        async with self._serve(self._legacy_search_fixture) as url:
            self.assertEqual(await asyncio.to_thread(self._pipeline(url).run, "Q1"), AnswerResult(
                "Q1", AnswerStatus.NO_MATCH, source=_SOURCE,
            ))
        self._assert_reads(1)

    async def test_date_time_or_missing_row_id_preserves_table_source(self) -> None:
        async with self._serve(self._legacy_search_fixture) as url:
            pipeline = self._pipeline(url)
            for row in (
                dict(_ROW, rental_start=Timestamp("2026-01-05")),
                {key: value for key, value in _ROW.items() if key != "row_id"},
            ):
                with self.subTest(row=row):
                    self.frame = DataFrame([row])
                    self.assertEqual(await asyncio.to_thread(pipeline.run, "Q1"), AnswerResult(
                        "Q1", AnswerStatus.INDETERMINATE, source=_SOURCE,
                        reason=AnswerReason.INVALID_SOURCE_DATA,
                    ))
        self._assert_reads(2)

    async def test_multiple_matches_preserve_only_table_source(self) -> None:
        self.frame = DataFrame([_ROW, dict(_ROW, row_id="event-002")])
        async with self._serve(self._legacy_search_fixture) as url:
            self.assertEqual(await asyncio.to_thread(self._pipeline(url).run, "Q1"), AnswerResult(
                "Q1", AnswerStatus.INDETERMINATE, source=_SOURCE,
                reason=AnswerReason.MULTIPLE_MATCHES,
            ))
        self._assert_reads(1)

    async def test_invalid_and_unimplemented_questions_make_no_requests(self) -> None:
        async with self._serve(self._production_server) as url:
            pipeline = self._pipeline(url)
            for question in (" Q1 ", "Q2", "Q3", "Q4", "Q5", "Q6"):
                reason = (
                    AnswerReason.INVALID_QUESTION_ID if question == " Q1 "
                    else AnswerReason.UNSUPPORTED_QUESTION_ID
                )
                self.assertEqual(await asyncio.to_thread(pipeline.run, question), AnswerResult(
                    question, AnswerStatus.FAILED, reason=reason,
                ))
        self.assertEqual(self.requests, [])
        self._assert_reads(0)

    async def test_q1_fails_without_a_cas_session_when_search_tool_is_removed(self) -> None:
        expected = AnswerResult("Q1", AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED)
        async with self._serve(self._production_server) as url:
            self.assertEqual(await asyncio.to_thread(self._pipeline(url, token="bad").run, "Q1"), expected)
            self._assert_reads(0)
            self.assertEqual(await asyncio.to_thread(self._pipeline(url).run, "Q1"), expected)
        self._assert_reads(1)
        self.assertEqual(self.sessions, [])

    async def test_unapproved_table_is_rejected_before_connecting(self) -> None:
        async with self._serve(self._production_server) as url:
            pipeline = self._pipeline(url, caslib="unapproved")
            self.assertEqual(await asyncio.to_thread(pipeline.run, "Q1"), AnswerResult(
                "Q1", AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED,
            ))
            probe = MCPTableProbe(url=url, token=_TOKEN, caslib="approved", table_name="events")
            with self.assertRaisesRegex(ValueError, "MCP lookup must use the approved CAS table"):
                await asyncio.to_thread(
                    probe.probe, caslib="approved", table_name=_ALTERNATE_TABLE, keyword=_EVENT,
                )
            with self.assertRaisesRegex(ValueError, "MCP lookup must use the configured CAS library"):
                await asyncio.to_thread(probe.read_table, caslib="unapproved", table_name="events")
        self.assertEqual(self.requests, [])
        self._assert_reads(0)

    async def test_legacy_rows_provide_columns_but_legacy_empty_has_no_evidence(self) -> None:
        rows = [_ROW]

        def server(port: int) -> FastMCP:
            mcp = FastMCP("Legacy CAS tool", port=port, stateless_http=True, json_response=True)

            @mcp.tool()
            def search_cas_table(keyword: str, table_name: str) -> _LegacyResult:
                return {"caslib": "approved", "table_name": "events", "matched_rows": rows}

            return mcp

        async with self._serve(server) as url:
            pipeline = self._pipeline(url)
            self.assertEqual(await asyncio.to_thread(pipeline.run, "Q1"), AnswerResult(
                "Q1", AnswerStatus.ANSWERED,
                answer=RentalAnswer("Example Music", "Concert", "2026-01-05", "2026-01-11"),
                source=AnswerSource("approved", "events", "event-001"),
            ))
            rows.append({"row_id": "event-002"})
            self.assertEqual(await asyncio.to_thread(pipeline.run, "Q1"), AnswerResult(
                "Q1", AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED,
            ))
            rows.clear()
            self.assertEqual(await asyncio.to_thread(pipeline.run, "Q1"), AnswerResult(
                "Q1", AnswerStatus.INDETERMINATE, source=_SOURCE,
                reason=AnswerReason.INVALID_SOURCE_DATA,
            ))

    async def test_mismatched_sources_and_contradictory_row_keys_return_query_failed(self) -> None:
        response: _CurrentResult = {
            "caslib": "approved", "table_name": "events", "columns": list(_ROW),
            "matched_rows": [_ROW],
        }

        def server(port: int) -> FastMCP:
            mcp = FastMCP("CAS response fixture", port=port, stateless_http=True, json_response=True)

            @mcp.tool()
            def search_cas_table(keyword: str, table_name: str) -> _CurrentResult:
                return response

            return mcp

        expected = AnswerResult("Q1", AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED)
        async with self._serve(server) as url:
            pipeline = self._pipeline(url)
            for field in ("caslib", "table_name"):
                with self.subTest(field=field):
                    original_value = response[field]
                    response[field] = "different"
                    self.assertEqual(await asyncio.to_thread(pipeline.run, "Q1"), expected)
                    response[field] = original_value
            response["matched_rows"] = [{key: value for key, value in _ROW.items() if key != "event"}]
            self.assertEqual(await asyncio.to_thread(pipeline.run, "Q1"), expected)

    async def test_next_read_waits_for_the_timed_out_read_to_close_its_session(self) -> None:
        self.release_fetch.clear()
        async with self._serve(self._production_server) as url:
            try:
                impatient = MCPTableProbe(url=url, token=_TOKEN, caslib="approved", timeout=0.3)
                with self.assertRaises(ExceptionGroup) as timeout_error:
                    await asyncio.wait_for(asyncio.to_thread(
                        impatient.read_table, caslib="approved", table_name="events",
                    ), timeout=2)
                timed_out, other_errors = timeout_error.exception.split(TimeoutError)
                self.assertIsNotNone(timed_out)
                self.assertIsNone(other_errors)
                self.assertTrue(self.fetch_started.is_set())
                self.sessions[0].close.assert_not_called()

                probe = MCPTableProbe(url=url, token=_TOKEN, caslib="approved", table_name="events")
                async with asyncio.TaskGroup() as pending:
                    full_read = pending.create_task(asyncio.to_thread(
                        probe.read_table, caslib="approved", table_name=_ALTERNATE_TABLE,
                    ))
                    try:
                        async with asyncio.timeout(2):
                            while not any(
                                request["method"] == "tools/call"
                                and request["params"]["arguments"] == {"table_name": _ALTERNATE_TABLE}
                                for request in self.requests
                            ):
                                await asyncio.sleep(0.01)
                        self.assertFalse(
                            await asyncio.to_thread(self.second_session_opened.wait, 0.25),
                            "The next read opened a CAS session before the timed-out read closed.",
                        )
                        self.sessions[0].close.assert_not_called()
                    finally:
                        self.release_fetch.set()

                full = full_read.result()
                self.assertEqual((full.caslib, full.table_name), ("approved", _ALTERNATE_TABLE))
                self.assertEqual(full.rows.to_dict("records"), [self.alternate_row])
            finally:
                self.release_fetch.set()

        calls = [request["params"] for request in self.requests if request["method"] == "tools/call"]
        self.assertEqual(calls, [
            {"name": "read_cas_table", "arguments": {"table_name": table_name}}
            for table_name in ("events", _ALTERNATE_TABLE)
        ])
        self.assertEqual(
            [(number, action) for number, action, _ in self.session_activity],
            [(number, action) for number in (1, 2)
             for action in ("open", "table.fetch", "session.endsession", "close")],
        )
        workers = {thread for _, _, thread in self.session_activity}
        self.assertEqual(len(workers), 1)
        worker = workers.pop()
        self.assertIsNot(worker, current_thread())
        self.assertFalse(worker.is_alive(), "HTTP shutdown did not stop the CAS worker.")
