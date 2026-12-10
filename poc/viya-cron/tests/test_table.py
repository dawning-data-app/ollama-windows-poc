"""Offline contract tests for CAS table operations."""

from pathlib import Path
import unittest
from unittest.mock import MagicMock, Mock, patch

from pandas import DataFrame
from pandas.testing import assert_frame_equal
from swat import CAS, SASDataFrame, option_context
from swat.dataframe import SASColumnSpec
from swat.cas.connection import RETRY_ACTION_CODE, SESSION_ABORTED_CODE
from swat.cas.response import CASResponse
from swat.cas.rest.connection import REST_CASConnection
from swat.cas.rest.response import REST_CASResponse
from swat.cas.results import CASResults
from swat.exceptions import SWATCASActionError, SWATError

from viya_cron.integration.table.gateway import CASTableOperationError, CASTablePromoteError, Gateway
from viya_cron.integration.table.protocols import Promoter, Reader, Writer


def cas_result(severity: int = 0, *, status: str | None = None, **values: object) -> CASResults:
    result = CASResults(values)
    result.severity = severity
    result.status = status
    return result


class GatewayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.session = Mock(spec=CAS)
        self.gateway = Gateway(self.session)

    def test_gateway_explicitly_inherits_the_protocols(self) -> None:
        self.assertEqual(Gateway.__bases__, (Reader, Writer, Promoter))
        self.session.assert_not_called()
        self.session.close.assert_not_called()

    def test_exists_maps_all_cas_states(self) -> None:
        for status, expected in ((0, False), (1, True), (2, True)):
            with self.subTest(status=status):
                self.session.retrieve.reset_mock(return_value=True)
                self.session.retrieve.return_value = cas_result(exists=status)
                self.assertIs(self.gateway.exists("Answers", caslib="TEST"), expected)
                self.session.retrieve.assert_called_once_with(
                    "table.tableExists", name="Answers", caslib="TEST"
                )

    def test_is_global_requires_global_scope(self) -> None:
        for status, expected in ((0, False), (1, False), (2, True)):
            with self.subTest(status=status):
                self.session.retrieve.return_value = cas_result(exists=status)
                self.assertIs(self.gateway.is_global("Answers", caslib="TEST"), expected)
        self.session.retrieve.assert_called_with("table.tableExists", name="Answers", caslib="TEST")
        self.session.retrieve.return_value = cas_result(exists=3)
        with self.assertRaisesRegex(ValueError, "Unexpected existence status"):
            self.gateway.is_global("Answers", caslib="TEST")
        self.session.retrieve.return_value = cas_result(2)
        with self.assertRaises(CASTableOperationError) as caught:
            self.gateway.is_global("Answers", caslib="TEST")
        self.assertEqual(caught.exception.operation, "is_global")

    def test_list_tables_keeps_order_and_case(self) -> None:
        self.session.retrieve.return_value = cas_result(
            TableInfo=SASDataFrame({"Name": ["Zebra", "alpha"], "Rows": [1, 0]})
        )
        self.assertEqual(self.gateway.list_tables(caslib="TEST"), ["Zebra", "alpha"])
        self.session.retrieve.assert_called_once_with("table.tableInfo", caslib="TEST")

    def test_list_tables_accepts_both_empty_responses(self) -> None:
        for result in (cas_result(), cas_result(TableInfo=DataFrame(columns=["Name"]))):
            with self.subTest(result=list(result)):
                self.session.retrieve.return_value = result
                self.assertEqual(self.gateway.list_tables(caslib="TEST"), [])

    def test_read_pushes_down_where_projection_and_limit(self) -> None:
        frame = SASDataFrame({"answer": ["yes"]}, index=[10])
        self.session.retrieve.return_value = cas_result(Fetch=frame)

        result = self.gateway.read(
            "Answers", caslib="TEST", columns=("answer",), where="id = 1", limit=1
        )

        self.assertIs(type(result), DataFrame)
        assert_frame_equal(result, DataFrame({"answer": ["yes"]}))
        self.session.retrieve.assert_called_once_with(
            "table.fetch", table={"name": "Answers", "caslib": "TEST", "where": "id = 1"},
            index=False, to=1, fetchvars=["answer"],
        )

    def test_read_all_combines_fetch_blocks_in_numeric_order(self) -> None:
        self.session.retrieve.return_value = cas_result(
            Fetch10=SASDataFrame({"id": range(30, 35)}),
            Fetch2=SASDataFrame({"id": range(20, 30)}),
            Fetch=SASDataFrame({"id": range(20)}),
        )

        assert_frame_equal(self.gateway.read("Answers", caslib="TEST"), DataFrame({"id": range(35)}))
        self.session.retrieve.assert_called_once_with(
            "table.fetch", table={"name": "Answers", "caslib": "TEST"}, index=False, to=2**63 - 2,
        )

    def test_read_fetch_retains_original_blocks_and_swat_column_metadata(self) -> None:
        first = SASDataFrame({"id": [1]}, colinfo={"id": SASColumnSpec("id", dtype="int64")})
        last = DataFrame({"label": ["x"]})
        self.session.retrieve.return_value = cas_result(Fetch10=last, Fetch2=first)

        fetched = self.gateway.read_fetch("Answers", caslib="TEST")

        self.assertIs(fetched.blocks[0], first)
        self.assertIs(fetched.blocks[1], last)
        self.assertEqual(first.colinfo["id"].dtype, "int64")
        self.assertEqual((fetched.caslib, fetched.name), ("TEST", "Answers"))
        self.session.retrieve.assert_called_once()

    def test_read_empty_fetch_keeps_column_names(self) -> None:
        self.session.retrieve.return_value = cas_result(Fetch=SASDataFrame(columns=["id"]))
        result = self.gateway.read("Answers", caslib="TEST")
        self.assertTrue(result.empty)
        self.assertEqual(result.columns.tolist(), ["id"])
        self.session.retrieve.assert_called_once()

    def test_read_missing_fetch_checks_filtered_count_and_preserves_projection(self) -> None:
        self.session.retrieve.side_effect = [cas_result(), cas_result(numrows=0)]

        result = self.gateway.read("Answers", caslib="TEST", columns=["answer"], where="id = 0")

        self.assertTrue(result.empty)
        self.assertEqual(result.columns.tolist(), ["answer"])
        self.session.retrieve.assert_called_with(
            "simple.numRows", table={"name": "Answers", "caslib": "TEST", "where": "id = 0"}
        )
        self.assertEqual(self.session.retrieve.call_count, 2)

    def test_read_missing_fetch_obtains_columns_for_an_empty_table(self) -> None:
        self.session.retrieve.side_effect = [
            cas_result(), cas_result(numrows=0), cas_result(ColumnInfo=DataFrame({"Column": ["id", "answer"]})),
        ]

        result = self.gateway.read("Answers", caslib="TEST")

        self.assertTrue(result.empty)
        self.assertEqual(result.columns.tolist(), ["id", "answer"])
        self.session.retrieve.assert_called_with("table.columnInfo", table={"name": "Answers", "caslib": "TEST"})

    def test_read_rejects_missing_fetch_for_nonempty_result(self) -> None:
        self.session.retrieve.side_effect = [cas_result(), cas_result(numrows=2)]
        with self.assertRaisesRegex(ValueError, "^Missing fetch blocks for a nonempty result$"):
            self.gateway.read("Answers", caslib="TEST")

    def test_read_rejects_invalid_limit_without_contacting_cas(self) -> None:
        for limit in (0, -1, True, 1.5, 2**63 - 1):
            with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, "^limit must be an integer"):
                self.gateway.read("Answers", caslib="TEST", limit=limit)
        self.session.retrieve.assert_not_called()

    def test_cas_action_failures_preserve_action_and_status(self) -> None:
        operations = (
            (
                "exists", "table.tableExists", "Table not found",
                lambda: self.gateway.exists("Missing", caslib="TEST"),
            ),
            (
                "list_tables", "table.tableInfo", "Access denied",
                lambda: self.gateway.list_tables(caslib="TEST"),
            ),
            (
                "read", "table.fetch", "Invalid WHERE expression",
                lambda: self.gateway.read("Answers", caslib="TEST"),
            ),
        )
        for name, action, status, operation in operations:
            with self.subTest(operation=name):
                self.session.retrieve.return_value = cas_result(severity=2, status=status, exists=0)
                with self.assertRaisesRegex(CASTableOperationError, f"^CAS table {name} failed$") as error:
                    operation()
                self.assertEqual(error.exception.operation, name)
                self.assertIsInstance(error.exception.__cause__, SWATError)
                self.assertEqual(str(error.exception.__cause__), f"{action} failed: {status}")

    def test_read_preserves_the_failed_fallback_action(self) -> None:
        self.session.retrieve.side_effect = [cas_result(), cas_result(severity=2)]

        with self.assertRaises(CASTableOperationError) as error:
            self.gateway.read("Answers", caslib="TEST")

        self.assertEqual(error.exception.operation, "read")
        self.assertIsInstance(error.exception.__cause__, SWATError)
        self.assertEqual(str(error.exception.__cause__), "simple.numRows failed: no CAS status reported")

    def test_swat_errors_preserve_operation_and_cause(self) -> None:
        cause = SWATError("synthetic diagnostic")
        self.session.retrieve.side_effect = cause
        self.session.upload.side_effect = cause
        operations = {
            "exists": lambda: self.gateway.exists("Answers", caslib="TEST"),
            "list_tables": lambda: self.gateway.list_tables(caslib="TEST"),
            "read": lambda: self.gateway.read("Answers", caslib="TEST"),
            "write": lambda: self.gateway.write("Answers", DataFrame({"id": [1]}), caslib="TEST"),
        }
        for name, operation in operations.items():
            with self.subTest(operation=name):
                with self.assertRaisesRegex(CASTableOperationError, f"^CAS table {name} failed$") as error:
                    operation()
                self.assertEqual(error.exception.operation, name)
                self.assertIs(error.exception.__cause__, cause)

    def test_malformed_responses_keep_validation_errors(self) -> None:
        self.session.retrieve.return_value = cas_result(exists=3)
        with self.assertRaisesRegex(ValueError, "^Unexpected existence status$"):
            self.gateway.exists("Answers", caslib="TEST")

        self.session.retrieve.return_value = cas_result(Fetch=None)
        with self.assertRaisesRegex(ValueError, "^Unexpected fetch block$"):
            self.gateway.read("Answers", caslib="TEST")

    def test_non_swat_errors_pass_through_unchanged(self) -> None:
        cause = OSError("synthetic diagnostic")
        self.session.retrieve.side_effect = cause
        with self.assertRaises(OSError) as error:
            self.gateway.list_tables(caslib="TEST")
        self.assertIs(error.exception, cause)

    def test_write_only_uploads_and_explicitly_controls_replace(self) -> None:
        frame = DataFrame({"id": [1]})
        self.session.upload.return_value = cas_result(casTable=object())

        self.assertIsNone(self.gateway.write("Answers", frame, caslib="TEST"))
        self.session.upload.assert_called_once_with(
            frame, casout={"name": "Answers", "caslib": "TEST", "replace": False, "promote": False}
        )
        self.session.upload.reset_mock()
        self.assertIsNone(self.gateway.write("Answers", frame, caslib="TEST", replace=True))
        self.session.upload.assert_called_once_with(
            frame, casout={"name": "Answers", "caslib": "TEST", "replace": True, "promote": False}
        )
        self.session.retrieve.assert_not_called()
        self.session.close.assert_not_called()

    def test_write_preserves_the_cas_status_without_retry(self) -> None:
        for output in ({}, {"casTable": object()}):
            with self.subTest(output=output):
                self.session.upload.reset_mock()
                self.session.upload.return_value = cas_result(
                    severity=2, status="Table already exists", **output
                )
                with self.assertRaisesRegex(CASTableOperationError, "^CAS table write failed$") as error:
                    self.gateway.write("Answers", DataFrame({"id": [1]}), caslib="TEST")
                self.assertEqual(error.exception.operation, "write")
                self.assertIsInstance(error.exception.__cause__, SWATError)
                self.assertEqual(str(error.exception.__cause__), "CAS.upload failed: Table already exists")
                self.session.upload.assert_called_once()

    def test_write_rejects_a_successful_upload_without_an_output_table(self) -> None:
        self.session.upload.return_value = cas_result()
        with self.assertRaisesRegex(ValueError, "^Upload did not return a CAS table$"):
            self.gateway.write("Answers", DataFrame({"id": [1]}), caslib="TEST")
        self.session.upload.assert_called_once()

    def test_write_does_not_pass_file_paths_to_the_sdk(self) -> None:
        with self.assertRaisesRegex(TypeError, "^data must be a pandas DataFrame$"):
            self.gateway.write("Answers", "local.csv", caslib="TEST")
        self.session.upload.assert_not_called()

    def test_locked_sdk_serializes_the_dataframe_before_rest_upload(self) -> None:
        session = object.__new__(CAS)
        session.server_features = {"csv-ints"}
        transport = Mock(spec=REST_CASConnection)
        session._sw_connection = transport
        uploaded: list[tuple[Path, str, dict[str, object]]] = []

        def inspect_upload(filename: str, params: dict[str, object]) -> object:
            path = Path(filename)
            self.addCleanup(path.unlink, missing_ok=True)
            uploaded.append((path, path.read_text(encoding="utf-8"), params))
            return Mock()

        transport.upload.side_effect = inspect_upload
        batch = DataFrame({
            "question_id": ["001"], "conclusion": ["核對通過"], "answer_state": ["已作答"],
            "written_at": ["2026-01-01T00:00:00Z"],
        }, dtype=object)
        with patch.object(CAS, "_get_results", return_value=cas_result(casTable=object())):
            Gateway(session).write("Answers", batch, caslib="TEST")
        transport.upload.assert_called_once()
        path, csv, params = uploaded[0]
        self.assertFalse(path.exists())
        self.assertEqual(csv, "question_id,conclusion,answer_state,written_at\n"
                         "001,核對通過,已作答,2026-01-01T00:00:00Z\n")
        self.assertEqual(params["importoptions"]["vars"], {
            column: {"type": "varchar"} for column in batch.columns
        })
        self.assertEqual(params["casout"], {
            "name": "Answers", "caslib": "TEST", "replace": False, "promote": False,
        })


class GatewayPromoteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.session = MagicMock(spec=CAS)
        self.gateway = Gateway(self.session)
        self.enterContext(option_context("cas.connection_retries", 1, "cas.print_messages", False))

    def response(self, severity: str, code: int, status: str = "", *messages: str) -> CASResponse:
        return CASResponse(REST_CASResponse({
            "disposition": {"severity": severity, "statusCode": code, "formattedStatus": status},
            "logEntries": [{"message": message} for message in messages],
        }), connection=self.session)

    def test_promote_invokes_once_with_explicit_source_and_target(self) -> None:
        self.session.__iter__.return_value = [self.response("Normal", 0)]
        self.gateway.promote("Stage", caslib="TEST", target="Answers")
        self.session.invoke.assert_called_once_with(
            "table.promote", name="Stage", caslib="TEST", target="Answers", targetLib="TEST", drop=True,
        )
        self.session.retrieve.assert_not_called()

    def test_promote_rejects_retry_configuration_before_invoke(self) -> None:
        with option_context("cas.connection_retries", 2):
            with self.assertRaises(CASTablePromoteError) as caught:
                self.gateway.promote("Stage", caslib="TEST", target="Answers")
        self.assertEqual(caught.exception.kind, "failed")
        self.session.invoke.assert_not_called()

    def test_promote_classifies_only_explicit_same_target_rejection_as_conflict(self) -> None:
        collision = "ERROR: The target table ANSWERS of the promotion already exists."
        for response, kind in (
            (self.response("Error", 1, "Action failed", collision), "name_conflict"),
            (self.response("Error", 1, collision.replace("ANSWERS", "Other")), "failed"),
            (self.response("Error", 1, "Not authorized"), "failed"),
        ):
            with self.subTest(kind=kind, status=response.disposition.status):
                self.session.reset_mock()
                self.session.__iter__.return_value = [response]
                with self.assertRaises(CASTablePromoteError) as caught:
                    self.gateway.promote("Stage", caslib="TEST", target="Answers")
                self.assertEqual(caught.exception.kind, kind)
                self.session.invoke.assert_called_once()

    def test_promote_uses_disposition_from_swat_action_error(self) -> None:
        response = self.response("Error", 1, "The target table Answers of the promotion already exists.")
        self.session.__iter__.side_effect = SWATCASActionError("raw message", response, self.session)
        with self.assertRaises(CASTablePromoteError) as caught:
            self.gateway.promote("Stage", caslib="TEST", target="Answers")
        self.assertEqual(caught.exception.kind, "name_conflict")
        self.assertNotIn("raw message", str(caught.exception))
        self.session.invoke.assert_called_once()

    def test_promote_never_resubmits_unconfirmed_actions(self) -> None:
        for responses in (
            [], [self.response("Warning", 1)], [self.response("Unknown", 1)],
            [self.response("Normal", 1)], [object()],
            [self.response("Error", RETRY_ACTION_CODE)],
            [self.response("Error", SESSION_ABORTED_CODE)],
        ):
            with self.subTest(responses=responses):
                self.session.reset_mock()
                self.session.__iter__.return_value = responses
                with self.assertRaises(CASTablePromoteError) as caught:
                    self.gateway.promote("Stage", caslib="TEST", target="Answers")
                self.assertEqual(caught.exception.kind, "unconfirmed")
                self.session.invoke.assert_called_once()

        self.session.reset_mock()
        self.session.invoke.side_effect = SWATError("lost response")
        with self.assertRaises(CASTablePromoteError) as caught:
            self.gateway.promote("Stage", caslib="TEST", target="Answers")
        self.assertEqual(caught.exception.kind, "unconfirmed")
        self.session.invoke.assert_called_once()
