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
from unittest.mock import ANY, Mock, call, patch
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
