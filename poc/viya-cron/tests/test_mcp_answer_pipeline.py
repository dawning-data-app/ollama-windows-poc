"""Exercise the HTTP answer path through real loopback MCP transport."""

import asyncio
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
import socket
from threading import Event, Thread, current_thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import httpx
from mcp import ClientSession
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult
from pandas import DataFrame
from starlette.middleware.base import BaseHTTPMiddleware
import uvicorn

from viya_cron.integration.config.models import Config
from viya_cron.integration.connection.factory import Factory
from viya_cron.windows_llm.agent import Agent
from viya_cron.windows_llm.answer_pipeline import (
    AnswerPipeline,
    ArenaCoverageAnswer,
    AnswerReason,
    AnswerResult,
    AnswerSource,
    AnswerStatus,
    CoverageAnswer,
    TableAnswerSource,
)
from viya_cron.windows_llm.async_mcp_table_probe import AsyncMCPTableProbe, MCPTableQueryError
from viya_cron.windows_llm.presentation.http_api import MCPClientConfig, OpenCodeClientConfig, create_app
from viya_cron.windows_llm.presentation.http_api.dependencies.providers import get_opencode_agent, open_mcp_session
from viya_cron.windows_llm.presentation.mcp_server import create_server
from viya_cron.windows_llm.questions.q2.handler import Q2Handler
from viya_cron.windows_llm.questions.q3.handler import Q3Handler
from viya_cron.windows_llm.questions.q4.handler import Q4Handler
from viya_cron.windows_llm.questions.q5.handler import Q5Handler
from viya_cron.windows_llm.questions.q6.handler import Q6Handler

from viya_cron.windows_llm.table_probe import (
    ARENA_MONTH_TABLES, ARENA_RENTAL_COLUMNS, CASTableReadResult, POC_SOURCE_MONTHS, TableReadProbe,
)

from test_question_handlers import rental


_EVENT = "2026Energy演唱會"
_TOKEN = "synthetic-test-token"
_API_TOKEN = "synthetic-api-token"
_CONCLUSION = "合成資料作答結論。"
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


class MCPAnswerPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.frame = DataFrame([_ROW])
        self.alternate_row = dict(_ROW, vendor="Alternate Music", row_id="event-alt", note="alternate table")
        self.sessions = []
        self.session_activity: list[tuple[int, str, Thread]] = []
        self.second_session_opened = Event()
        self.requests = []
        self.arena_tables = {}
        self.arena_calls = []
        self.arena_failure = None
        self.vanishing_table = None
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
                exists = name in self.arena_tables
                if exists and name == self.vanishing_table:
                    del self.arena_tables[name]
                return _FetchResult(exists=int(exists))
            frame = self.arena_tables[name]
            if action == "simple.numRows":
                return _FetchResult(numrows=0)
            if action == "table.columnInfo":
                return _FetchResult(ColumnInfo=DataFrame({"Column": frame.columns}))
            self.assertEqual(action, "table.fetch")
            return _FetchResult() if frame.empty else _FetchResult(Fetch=frame)
        self.assertEqual(table["caslib"], "approved")
        self.assertIn(table["name"], ("events", _ALTERNATE_TABLE))
        frame = self.frame if table["name"] == "events" else DataFrame([self.alternate_row])
        if action == "simple.numRows":
            return _FetchResult(numrows=len(frame))
        if action == "table.columnInfo":
            return _FetchResult(ColumnInfo=DataFrame({"Column": frame.columns}))
        self.assertEqual(action, "table.fetch")
        self.fetch_started.set()
        if not self.release_fetch.wait(5):
            raise RuntimeError("Synthetic CAS read failure.")
        return _FetchResult() if frame.empty else _FetchResult(Fetch=frame)

    def _production_server(self, port: int) -> FastMCP:
        return create_server(
            self.provider, caslib="approved", token=_TOKEN, port=port,
        )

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

    def _probe(self, url: str, timeout: float = 5.0) -> AsyncMCPTableProbe:
        config = MCPClientConfig(url=url, token=_TOKEN, timeout=timeout)
        return AsyncMCPTableProbe(open_session=partial(open_mcp_session, config), timeout=timeout)

    @asynccontextmanager
    async def _http_answers(self, mcp_url: str):
        app = create_app(
            api_token=_API_TOKEN,
            opencode_client_config=OpenCodeClientConfig(base_url="http://127.0.0.1:14096", model="ollama/test"),
            mcp_client_config=MCPClientConfig(url=mcp_url, token=_TOKEN),
        )
        agent = Mock(spec=Agent)
        agent.generate.return_value = _CONCLUSION
        app.dependency_overrides[get_opencode_agent] = lambda: agent
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            async def answer(question_id: str) -> AnswerResult:
                response = await client.post(
                    "/v1/answers",
                    headers={"Authorization": f"Bearer {_API_TOKEN}"},
                    json={"question_id": question_id},
                )
                self.assertEqual(response.status_code, 200, response.text)
                result, _ = agent.generate.await_args.args
                self.assertEqual(response.json(), {
                    "question_id": question_id,
                    "conclusion": _CONCLUSION,
                    "answer_state": result.status.value,
                })
                self.assertEqual(result.question_id, question_id)
                return result

            yield answer

    def _assert_reads(self, count: int) -> None:
        calls = [request for request in self.requests if request["method"] == "tools/call"]
        self.assertEqual([call["params"] for call in calls], [
            {"name": "read_cas_table", "arguments": {"table_name": "events"}},
        ] * count)

    async def test_reads_two_named_tables_without_a_fixed_probe_table(self) -> None:
        async with self._serve(self._production_server) as url:
            probe = self._probe(url)
            for table_name, row in (("events", _ROW), (_ALTERNATE_TABLE, self.alternate_row)):
                with self.subTest(table_name=table_name):
                    result = await probe.read_table(table_name=table_name)
                    self.assertEqual(result.table_name, table_name)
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

    async def test_named_tools_reject_wrong_tables_or_inconsistent_rows(self) -> None:
        session = Mock(spec=ClientSession)

        @asynccontextmanager
        async def open_session():
            yield session

        probe = AsyncMCPTableProbe(open_session=open_session, timeout=5)
        for lookup, payload in (
            (probe.read_table, {"table_name": _ALTERNATE_TABLE, "columns": [], "rows": []}),
            (probe.read_table, {"table_name": "events", "columns": list(_ROW), "rows": [{"event": _ROW["event"]}]}),
            (probe.table_exists, {"table_name": _ALTERNATE_TABLE, "exists": True}),
            (probe.table_exists, {"table_name": "events", "exists": 1}),
        ):
            with self.subTest(payload=payload):
                session.call_tool.return_value = CallToolResult(content=[], structuredContent=payload)
                with self.assertRaises(MCPTableQueryError):
                    await lookup(table_name="events")

    def test_legacy_single_table_assembly_still_answers_q2_through_q6(self) -> None:
        probe = Mock(spec=TableReadProbe)
        probe.read_table.return_value = CASTableReadResult("approved", "events", DataFrame(_reference_rows()))
        args = {"caslib": "approved", "table_name": "events"}
        pipeline = AnswerPipeline(
            q2_handler=Q2Handler(probe, **args),
            q3_handler=Q3Handler(probe, **args),
            q4_handler=Q4Handler(probe, **args),
            q5_handler=Q5Handler(probe, **args),
            q6_handler=Q6Handler(probe, **args),
        )
        q2, q3, q4, q5, q6 = [pipeline.run(f"Q{number}") for number in range(2, 7)]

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
        self.assertEqual(probe.read_table.call_count, 5)
        self.assertEqual(probe.read_table.call_args.kwargs, args)

    async def test_reads_only_the_months_required_for_each_answer(self) -> None:
        rows = _reference_rows()
        self.arena_tables = {
            ARENA_MONTH_TABLES[month]: _raw_month(row for row in rows if row["source_month"] == month)
            for month in POC_SOURCE_MONTHS
        }
        async with self._serve(self._production_server) as url, self._http_answers(url) as answer:
            results = []
            for number, months in enumerate((
                ("2026-07", "2026-08"), POC_SOURCE_MONTHS, ("2026-08",), ("2026-07",), (),
            ), start=2):
                self.arena_calls.clear()
                result = await answer(f"Q{number}")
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
                    result.sources,
                    tuple(TableAnswerSource(ARENA_MONTH_TABLES[month]) for month in (months or POC_SOURCE_MONTHS)),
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
        async with self._serve(self._production_server) as url, self._http_answers(url) as answer:
            missing = await answer("Q2")
            self.assertEqual(missing.reason, AnswerReason.SOURCE_MISSING)
            self.assertIsNone(missing.source)
            self.assertIsNone(missing.answer)
            self.assertIsNone(missing.evidence)

            for failure in ("table.tableExists", "table.fetch"):
                self.arena_tables[august] = _raw_month([])
                self.arena_failure = (failure, august)
                result = await answer("Q2")
                self.assertEqual((result.reason, result.source), (AnswerReason.QUERY_FAILED, missing.source))
                self.assertIsNone(result.answer)
            self.arena_failure = None

            self.arena_tables[august] = _raw_month([]).drop(columns="廠商")
            invalid = await answer("Q2")
            self.assertEqual(invalid.reason, AnswerReason.INVALID_SOURCE_DATA)
            self.assertEqual(invalid.source, TableAnswerSource(august))
            self.assertIsNone(invalid.answer)
            self.arena_tables[august] = _raw_month([])
            empty = await answer("Q2")
            self.assertEqual((empty.status, empty.answer.total_days), (AnswerStatus.ANSWERED, 7))
            self.assertEqual(len(empty.sources), 2)

            self.arena_tables[july] = _raw_month([])
            no_match = await answer("Q2")
            self.assertEqual(no_match.status, AnswerStatus.NO_MATCH)

    async def test_coverage_preserves_gaps_and_reads_november_only_when_present(self) -> None:
        january = ARENA_MONTH_TABLES["2026-01"]
        november = ARENA_MONTH_TABLES["2026-11"]
        async with self._serve(self._production_server) as url, self._http_answers(url) as answer:
            empty = await answer("Q6")
            self.assertEqual(empty.answer, ArenaCoverageAnswer(None, None, None))
            self.assertEqual(empty.reason, AnswerReason.INSUFFICIENT_COVERAGE)
            self.assertEqual(self.arena_calls, [
                ("table.tableExists", name) for name in ARENA_MONTH_TABLES.values()
            ])
            self.arena_failure = ("table.tableExists", january)
            failed = await answer("Q6")
            self.assertEqual(failed.reason, AnswerReason.QUERY_FAILED)
            self.assertIsNone(failed.answer)
            self.arena_failure = None

            self.arena_tables[january] = _raw_month([])
            for day, has_records in ((None, False), (13, False), (15, True)):
                self.arena_calls.clear()
                self.arena_tables[november] = _raw_month([] if day is None else [rental("nov", 11, day, day)])
                covered = await answer("Q6")
                self.assertEqual(covered.status, AnswerStatus.ANSWERED)
                self.assertEqual(covered.answer, ArenaCoverageAnswer(
                    "2026-01", "2026-11", has_records, available_months=("2026-01", "2026-11"),
                ))
                self.assertEqual(self.arena_calls, [
                    *(("table.tableExists", name) for name in ARENA_MONTH_TABLES.values()),
                    ("table.tableExists", november), ("table.fetch", november),
                    *([("simple.numRows", november), ("table.columnInfo", november)] if day is None else []),
                ])
                self.assertEqual(covered.sources, (TableAnswerSource(january), TableAnswerSource(november)))
                self.assertEqual(len(covered.evidence.row_sources), int(has_records))
                if has_records:
                    row, = covered.evidence.row_sources
                    self.assertEqual((row.source, row.row_position), (TableAnswerSource(november), 1))

            self.arena_calls.clear()
            self.vanishing_table = november
            missing_after_inventory = await answer("Q6")
            self.assertEqual(missing_after_inventory.reason, AnswerReason.SOURCE_MISSING)
            self.assertEqual(self.arena_calls, [
                *(("table.tableExists", name) for name in ARENA_MONTH_TABLES.values()),
                ("table.tableExists", november),
            ])

    async def test_named_read_preserves_columns_when_cas_returns_zero_rows(self) -> None:
        self.frame = DataFrame(columns=list(_ROW))
        async with self._serve(self._production_server) as url:
            probe = self._probe(url)
            result = await probe.read_table(table_name="events")
        self.assertEqual(result.table_name, "events")
        self.assertTrue(result.rows.empty)
        self.assertEqual(list(result.rows.columns), list(_ROW))
        self._assert_reads(1)
        session, = self.sessions
        self.assertEqual([call.args[0] for call in session.retrieve.call_args_list], [
            "table.fetch", "simple.numRows", "table.columnInfo", "session.endsession",
        ])

    async def test_next_read_waits_for_the_timed_out_read_to_close_its_session(self) -> None:
        self.release_fetch.clear()
        async with self._serve(self._production_server) as url:
            try:
                impatient = self._probe(url, timeout=0.3)
                with self.assertRaises(MCPTableQueryError):
                    await asyncio.wait_for(impatient.read_table(table_name="events"), timeout=2)
                self.assertTrue(self.fetch_started.is_set())
                self.sessions[0].close.assert_not_called()

                probe = self._probe(url)
                async with asyncio.TaskGroup() as pending:
                    full_read = pending.create_task(probe.read_table(table_name=_ALTERNATE_TABLE))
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
                self.assertEqual(full.table_name, _ALTERNATE_TABLE)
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
