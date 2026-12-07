"""Offline tests of the manual CAS acceptance command."""

from contextlib import redirect_stderr, redirect_stdout
import getpass
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import ANY, MagicMock, Mock, call, patch
import warnings

from pandas import DataFrame
from pandas.testing import assert_frame_equal
from swat.cas.results import CASResults
from swat.exceptions import SWATError

from viya_cron import cas_table_e2e


def cas_result(severity: int = 0, *, status: str = "", **values: object) -> CASResults:
    result = CASResults(values)
    result.severity = severity
    result.status = status
    return result


class CasTableE2ETests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / "example.pem").write_text("synthetic CA", encoding="utf-8")
        config = self.root / "case.env"
        config.write_text(
            "VIYA_CAS_URL=https://cas.example.invalid:55232\n"
            "VIYA_CAS_AUTH=password\n"
            "VIYA_CAS_USER=sample-user\n"
            "CAS_CLIENT_SSL_CA_LIST=example.pem\n",
            encoding="utf-8",
        )
        self.args = ["--input-root", str(self.root), "--config", str(config), "--caslib", "TEST"]
        self.secret = "synthetic-credential"
        self.session = Mock()
        self.session.builtins.serverStatus.return_value = cas_result()
        self.session.upload.return_value = cas_result(casTable=object())
        self.read_result = cas_result(Fetch=DataFrame({
            "id": [2.0, 1.0], "label": ["beta", "alpha"],
        }))
        self.cleanup_result = cas_result()
        self.session.retrieve.side_effect = self.retrieve
        self.cas = self.enterContext(patch.object(cas_table_e2e.swat, "CAS", return_value=self.session))
        self.commit = self.enterContext(
            patch.object(cas_table_e2e, "_verified_commit", return_value="f" * 40)
        )
        self.terminal = self.enterContext(
            patch.object(cas_table_e2e.sys.stdin, "isatty", return_value=True)
        )
        self.password = self.enterContext(
            patch.object(cas_table_e2e.getpass, "getpass", return_value=self.secret)
        )

    def retrieve(self, action: str, **kwargs: object) -> CASResults:
        if action == "table.fetch":
            return self.read_result
        if action == "session.endsession":
            return self.cleanup_result
        raise AssertionError(f"Unexpected action {action}")

    def execute(self, expected_exit: int, args: list[str] | None = None) -> dict:
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cas_table_e2e.main(self.args if args is None else args)
        self.assertEqual(code, expected_exit)
        self.assertNotIn(self.secret, stdout.getvalue())
        self.assertNotIn("sample-user", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")
        return json.loads(stdout.getvalue())

    def test_login_and_table_use_one_session_and_cleanup(self) -> None:
        result = self.execute(0)
        self.assertEqual(result["commit"], "f" * 40)
        self.assertEqual(result["swat"], "1.17.2")
        for stage in ("connection", "login", "write", "read", "compare", "cleanup", "status"):
            self.assertEqual(result[stage], "passed")
        self.cas.assert_called_once_with(
            "cas.example.invalid", port=55232, username="sample-user", password=self.secret,
            protocol="https", path="", ssl_ca_list=str(self.root / "example.pem"),
        )
        name = result["table"]
        self.assertRegex(name, r"^e2e_[0-9a-f]{24}$")
        self.assertEqual(self.session.mock_calls, [
            call.builtins.serverStatus(),
            call.upload(ANY, casout={"name": name, "caslib": "TEST", "replace": False, "promote": False}),
            call.retrieve(
                "table.fetch", table={"name": name, "caslib": "TEST"},
                index=False, to=2**63 - 2,
            ),
            call.retrieve("session.endsession", _messagelevel="error", _apptag="UI"),
            call.close(),
        ])
        payload = self.session.upload.call_args.args[0]
        assert_frame_equal(payload, DataFrame({"id": [1, 2], "label": ["alpha", "beta"]}))
        next_result = self.execute(0)
        self.assertNotEqual(next_result["table"], name)

    def test_login_rejection_and_uncertainty_skip_table_operations(self) -> None:
        for severity, exit_code, state in ((2, 1, "failed"), (1, 3, "unconfirmed")):
            with self.subTest(severity=severity):
                self.session.reset_mock()
                self.session.builtins.serverStatus.return_value = cas_result(severity)
                result = self.execute(exit_code)
                self.assertEqual(result["login"], state)
                self.assertEqual(result["write"], "not_run")
                self.assertEqual(result["read"], "not_run")
                self.assertEqual(result["cleanup"], "passed")
                self.session.upload.assert_not_called()
                self.session.retrieve.assert_called_once_with(
                    "session.endsession", _messagelevel="error", _apptag="UI",
                )
                self.session.close.assert_called_once_with()

    def test_constructor_failure_does_not_claim_session_cleanup(self) -> None:
        def malformed_response(*args: object, **kwargs: object) -> None:
            self.assertEqual(cas_table_e2e.swat.get_option("cas.connection_retries"), 1)
            print(self.secret)
            print(self.secret, file=sys.stderr)
            raise SWATError(self.secret)

        self.cas.side_effect = malformed_response
        result = self.execute(3)
        self.assertEqual(result["connection"], "unconfirmed")
        self.assertEqual(result["login"], "not_run")
        self.assertEqual(result["cleanup"], "unconfirmed")
        self.session.close.assert_not_called()

    def test_write_rejection_keeps_primary_failure_when_cleanup_is_unconfirmed(self) -> None:
        self.session.upload.return_value = cas_result(2, status=self.secret)
        self.cleanup_result = cas_result(2, status=self.secret)
        result = self.execute(1)
        self.assertEqual(result["reason"], "write_rejected")
        self.assertEqual(result["login"], "passed")
        self.assertEqual(result["write"], "failed")
        self.assertEqual(result["cleanup"], "unconfirmed")
        self.session.close.assert_called_once_with()

    def test_read_rejection_and_transport_failure_are_distinct(self) -> None:
        def disconnected(action: str, **kwargs: object) -> CASResults:
            if action == "table.fetch":
                raise SWATError(self.secret)
            return self.retrieve(action, **kwargs)

        self.read_result = cas_result(2, status=self.secret)
        result = self.execute(1)
        self.assertEqual(result["reason"], "read_rejected")
        self.assertEqual(result["cleanup"], "passed")

        self.session.retrieve.side_effect = disconnected
        result = self.execute(3)
        self.assertEqual(result["reason"], "read_unconfirmed")
        self.assertEqual(result["cleanup"], "passed")

    def test_schema_count_and_value_mismatches_fail_the_comparison(self) -> None:
        for frame in (
            DataFrame({"id": [1, 2], "other": ["alpha", "beta"]}),
            DataFrame({"id": [1], "label": ["alpha"]}),
            DataFrame({"id": [1, 2], "label": ["alpha", self.secret]}),
        ):
            with self.subTest(columns=list(frame.columns), count=len(frame)):
                self.read_result = cas_result(Fetch=frame)
                result = self.execute(1)
                self.assertEqual(result["reason"], "data_mismatch")
                self.assertEqual(result["read"], "passed")
                self.assertEqual(result["compare"], "failed")
                self.assertEqual(result["cleanup"], "passed")

    def test_cleanup_failure_with_a_successful_read_write_is_unconfirmed(self) -> None:
        self.session.close.side_effect = SWATError(self.secret)
        result = self.execute(3)
        self.assertEqual(result["compare"], "passed")
        self.assertEqual(result["cleanup"], "unconfirmed")
        self.assertEqual(result["reason"], "cleanup_unconfirmed")

    def test_preflight_errors_skip_all_cas_requests(self) -> None:
        self.commit.side_effect = cas_table_e2e._PreflightError("project_inputs_changed")
        self.assertEqual(self.execute(2)["reason"], "project_inputs_changed")
        self.commit.side_effect = None
        (self.root / "example.pem").unlink()
        result = self.execute(2)
        self.assertEqual(result["reason"], "invalid_ca_file")
        self.assertEqual(result["connection"], "not_run")
        self.password.assert_not_called()
        self.cas.assert_not_called()

    def test_terminal_preflight_never_falls_back_to_echoed_input(self) -> None:
        self.terminal.return_value = False
        self.assertEqual(self.execute(2)["reason"], "hidden_terminal_required")
        self.password.assert_not_called()

        def no_hidden_input(*args: object) -> str:
            warnings.warn(self.secret, getpass.GetPassWarning)
            self.fail("Fell back to echoed password input")

        self.terminal.return_value = True
        self.password.side_effect = no_hidden_input
        self.assertEqual(self.execute(2)["reason"], "hidden_input_unavailable")
        self.cas.assert_not_called()

    def test_invalid_arguments_do_not_echo_input(self) -> None:
        result = self.execute(2, [*self.args, "--password", self.secret])
        self.assertEqual(result["reason"], "invalid_arguments")
        self.cas.assert_not_called()

    def publish_sessions(self, data: DataFrame | None = None) -> tuple[MagicMock, Mock, Mock]:
        if data is None:
            data = cas_table_e2e._publish_fixture()
        writer, verifier = MagicMock(), Mock()
        writer.upload.return_value = cas_result(casTable=object())
        writer.__iter__.return_value = [SimpleNamespace(disposition=SimpleNamespace(
            severity=0, status_code=0,
        ))]
        writer.retrieve.side_effect = [cas_result(exists=0), cas_result(Fetch=data), cas_result()]
        verifier.retrieve.side_effect = [cas_result(exists=2), cas_result(Fetch=data), cas_result()]
        self.cas.reset_mock()
        self.cas.side_effect = [writer, verifier]
        return writer, verifier, self.cas

    def execute_publish(self, expected_exit: int) -> dict:
        return self.execute(expected_exit, [*self.args, "--publish-table", "POC_Acceptance"])

    def test_publish_writes_once_and_confirms_after_writer_closes(self) -> None:
        readback = cas_table_e2e._publish_fixture().iloc[::-1].copy()
        readback.loc[0, "written_at"] = "2026-01-01T08:00:00+08:00"
        writer, verifier, connect = self.publish_sessions(readback)
        timeline = Mock()
        timeline.attach_mock(writer, "writer")
        timeline.attach_mock(verifier, "verifier")
        timeline.attach_mock(connect, "connect")

        result = self.execute_publish(0)

        self.assertEqual(result["mode"], "publish")
        self.assertEqual(result["stage"], "close_verify_session")
        self.assertEqual(result["write_session_cleanup"], "passed")
        self.assertEqual(result["verify_session_cleanup"], "passed")
        staging = writer.upload.call_args.kwargs["casout"]["name"]
        self.assertNotEqual(staging, result["table"])
        payload = writer.upload.call_args.args[0]
        self.assertEqual(len(payload), 6)
        self.assertEqual(payload.loc[0, "answer_state"], "已作答")
        self.assertEqual(timeline.mock_calls, [
            call.connect(ANY, port=55232, username="sample-user", password=self.secret,
                         protocol="https", path="", ssl_ca_list=ANY),
            call.writer.retrieve("table.tableExists", name="POC_Acceptance", caslib="TEST"),
            call.writer.upload(ANY, casout={"name": staging, "caslib": "TEST",
                                          "replace": False, "promote": False}),
            call.writer.retrieve("table.fetch", table={"name": staging, "caslib": "TEST"},
                                 index=False, to=2**63 - 2),
            call.writer.invoke("table.promote", name=staging, caslib="TEST",
                               target="POC_Acceptance", targetLib="TEST", drop=True),
            call.writer.__iter__(),
            call.writer.retrieve("session.endsession", _messagelevel="error", _apptag="UI"),
            call.writer.close(),
            call.connect(ANY, port=55232, username="sample-user", password=self.secret,
                         protocol="https", path="", ssl_ca_list=ANY),
            call.verifier.retrieve("table.tableExists", name="POC_Acceptance", caslib="TEST"),
            call.verifier.retrieve("table.fetch", table={"name": "POC_Acceptance", "caslib": "TEST"},
                                   index=False, to=2**63 - 2),
            call.verifier.retrieve("session.endsession", _messagelevel="error", _apptag="UI"),
            call.verifier.close(),
        ])

    def test_partial_batch_and_invalid_fixture(self) -> None:
        partial = cas_table_e2e._publish_fixture().iloc[:2].copy()
        writer, _, connect = self.publish_sessions(partial)
        with patch.object(cas_table_e2e, "_publish_fixture", return_value=partial):
            self.execute_publish(0)
        self.assertEqual(len(writer.upload.call_args.args[0]), 2)

        connect.reset_mock()
        invalid = partial.assign(conclusion="文字 ")
        with patch.object(cas_table_e2e, "_publish_fixture", return_value=invalid):
            result = self.execute_publish(2)
        self.assertEqual(result["stage"], "validate")
        connect.assert_not_called()

    def test_invalid_target_skips_config_and_connection(self) -> None:
        result = self.execute(2, [*self.args, "--publish-table", " "])
        self.assertEqual(result["reason"], "invalid_publish_table")
        self.commit.assert_not_called()
        self.cas.assert_not_called()

    def test_existing_target_preserves_table_without_upload(self) -> None:
        writer, _, connect = self.publish_sessions()
        writer.retrieve.side_effect = [cas_result(exists=2), cas_result()]
        result = self.execute_publish(1)
        self.assertEqual((result["kind"], result["stage"]), ("name_conflict", "check_target"))
        writer.upload.assert_not_called()
        writer.invoke.assert_not_called()
        connect.assert_called_once()

    def test_upload_and_staging_mismatch_stop_before_promote(self) -> None:
        for stage in ("upload", "verify_stage"):
            with self.subTest(stage=stage):
                writer, _, connect = self.publish_sessions()
                if stage == "upload":
                    writer.upload.return_value = cas_result(2, status=self.secret)
                    writer.retrieve.side_effect = [cas_result(exists=0), cas_result(2)]
                else:
                    wrong = cas_table_e2e._publish_fixture().assign(conclusion=self.secret)
                    writer.retrieve.side_effect = [cas_result(exists=0), cas_result(Fetch=wrong), cas_result()]
                result = self.execute_publish(1)
                self.assertEqual((result["kind"], result["stage"]), ("failed", stage))
                if stage == "upload":
                    self.assertEqual(result["write_session_cleanup"], "unconfirmed")
                writer.invoke.assert_not_called()
                connect.assert_called_once()

    def test_race_conflict_rejection_and_lost_reply_do_not_open_verification(self) -> None:
        for kind, code, status in (
            ("name_conflict", 1, "The target table POC_Acceptance of the promotion already exists."),
            ("failed", 1, "No permission"),
            ("unconfirmed", 3, None),
        ):
            with self.subTest(kind=kind):
                writer, _, connect = self.publish_sessions()
                if status is None:
                    writer.invoke.side_effect = SWATError(self.secret)
                else:
                    writer.__iter__.return_value = [SimpleNamespace(
                        disposition=SimpleNamespace(severity=2, status_code=1, status=status), messages=[],
                    )]
                result = self.execute_publish(code)
                self.assertEqual((result["kind"], result["stage"]), (kind, "promote"))
                writer.invoke.assert_called_once()
                self.assertEqual([invocation.args[0] for invocation in writer.retrieve.call_args_list],
                                 ["table.tableExists", "table.fetch", "session.endsession"])
                connect.assert_called_once()

    def test_writer_cleanup_failure_stops_before_opening_verification(self) -> None:
        writer, _, connect = self.publish_sessions()
        writer.close.side_effect = SWATError(self.secret)
        result = self.execute_publish(3)
        self.assertEqual((result["kind"], result["stage"]), ("unconfirmed", "close_write_session"))
        self.assertEqual(result["write_session_cleanup"], "unconfirmed")
        self.assertEqual(result["verify_session_cleanup"], "not_run")
        connect.assert_called_once()

    def test_connection_failures_before_and_after_promote_are_distinct(self) -> None:
        writer, _, connect = self.publish_sessions()
        connect.side_effect = SWATError(self.secret)
        result = self.execute_publish(1)
        self.assertEqual((result["kind"], result["stage"]), ("failed", "open_write_session"))
        writer.invoke.assert_not_called()

        writer, _, connect = self.publish_sessions()
        connect.side_effect = [writer, SWATError(self.secret)]
        result = self.execute_publish(3)
        self.assertEqual((result["kind"], result["stage"]), ("unconfirmed", "open_verify_session"))
        self.assertEqual(result["write_session_cleanup"], "passed")
        self.assertEqual(result["verify_session_cleanup"], "not_run")

    def test_global_scope_and_full_readback_are_required(self) -> None:
        for scope in (1, 2):
            with self.subTest(scope=scope):
                _, verifier, _ = self.publish_sessions()
                responses = [cas_result(exists=scope)]
                if scope == 2:
                    responses.append(cas_result(Fetch=cas_table_e2e._publish_fixture().iloc[:-1]))
                verifier.retrieve.side_effect = [*responses, cas_result()]
                result = self.execute_publish(3)
                self.assertEqual((result["kind"], result["stage"]), ("unconfirmed", "verify_global"))
                self.assertEqual(result["verify_session_cleanup"], "passed")
                verifier.close.assert_called_once()

    def test_verified_batch_with_failed_verifier_cleanup_stays_published(self) -> None:
        _, verifier, _ = self.publish_sessions()
        verifier.close.side_effect = SWATError(self.secret)
        result = self.execute_publish(1)
        self.assertEqual((result["kind"], result["stage"]), ("failed", "close_verify_session"))
        self.assertEqual(result["verify_session_cleanup"], "unconfirmed")


class VerifiedCommitTests(unittest.TestCase):
    def test_verifies_committed_project_inputs_and_rejects_local_source(self) -> None:
        root = Path(self.enterContext(TemporaryDirectory()))

        def git(*args: str) -> str:
            return subprocess.run(
                ["git", "-C", str(root), "-c", "core.hooksPath=/dev/null", *args],
                capture_output=True, text=True, check=True,
            ).stdout.strip()

        git("init", "--quiet")
        entry = root / "src" / "viya_cron" / "cas_table_e2e.py"
        entry.parent.mkdir(parents=True)
        entry.write_text("# test entry\n", encoding="utf-8")
        for name in ("pyproject.toml", "uv.lock", ".python-version"):
            (root / name).touch()
        (root / ".gitignore").write_text("shadow.py\n__pycache__/\n", encoding="utf-8")
        git("add", ".")
        git(
            "-c", "user.name=CAS test", "-c", "user.email=cas-test@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "Test snapshot",
        )
        expected = git("rev-parse", "HEAD")
        (root / "outside-project-inputs.txt").touch()
        cache = entry.parent / "__pycache__"
        cache.mkdir()
        (cache / "cas_table_e2e.cpython-312.pyc").touch()
        self.assertEqual(cas_table_e2e._verified_commit(root), expected)

        for extra in (entry.parent / "extra.py", entry.parent / "shadow.py"):
            extra.touch()
            with self.assertRaisesRegex(cas_table_e2e._PreflightError, "project_inputs_changed"):
                cas_table_e2e._verified_commit(root)
            extra.unlink()

        (root / "uv.lock").write_text("changed\n", encoding="utf-8")
        with self.assertRaisesRegex(cas_table_e2e._PreflightError, "project_inputs_changed"):
            cas_table_e2e._verified_commit(root)
