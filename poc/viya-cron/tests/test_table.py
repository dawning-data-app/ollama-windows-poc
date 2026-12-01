"""Offline contract tests for CAS table operations."""

from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from pandas import DataFrame
from pandas.testing import assert_frame_equal
from swat import CAS, SASDataFrame
from swat.cas.rest.connection import REST_CASConnection
from swat.cas.results import CASResults
from swat.exceptions import SWATError

from viya_cron.integration.table.gateway import CASTableOperationError, Gateway
from viya_cron.integration.table.protocols import Reader, Writer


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
        self.assertEqual(Gateway.__bases__, (Reader, Writer))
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
        with patch.object(CAS, "_get_results", return_value=cas_result(casTable=object())):
            Gateway(session).write("Answers", DataFrame({"id": [1], "answer": ["核對通過"]}), caslib="TEST")
        transport.upload.assert_called_once()
        path, csv, params = uploaded[0]
        self.assertFalse(path.exists())
        self.assertEqual(csv, "id,answer\n1,核對通過\n")
        self.assertEqual(params["casout"], {
            "name": "Answers", "caslib": "TEST", "replace": False, "promote": False,
        })
