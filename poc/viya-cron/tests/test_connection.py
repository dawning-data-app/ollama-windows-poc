"""Offline contract tests for the CAS connection provider."""

from pathlib import Path
from tempfile import TemporaryDirectory
import traceback
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call

from viya_cron.integration.config.models import Config
from viya_cron.integration.connection.factory import Factory


PASSWORD = " synthetic-secret "
END_SESSION = call.retrieve("session.endsession", _messagelevel="error", _apptag="UI")


def make_session() -> Mock:
    session = Mock(spec=["retrieve", "close"])
    session.retrieve.return_value = SimpleNamespace(severity=0)
    return session


class ConnectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.input_root = Path(self.enterContext(TemporaryDirectory()))
        self.config_values = {
            "VIYA_CAS_URL": "https://cas.example.invalid:55232/@route,blue/cas",
            "VIYA_CAS_AUTH": "password",
            "VIYA_CAS_USER": "synthetic-user",
            "CAS_CLIENT_SSL_CA_LIST": "security/pems/synthetic.pem",
        }
        self.config = Config.create(self.config_values)
        self.session = make_session()
        self.constructor = Mock(return_value=self.session)
        self.factory = Factory(self.constructor, input_root=self.input_root)

    def test_opens_on_entry_with_explicit_arguments_and_a_fresh_session(self) -> None:
        next_session = make_session()
        self.constructor.side_effect = [self.session, next_session]
        provider = self.factory.create(self.config, PASSWORD)
        scope = provider.connect()
        self.constructor.assert_not_called()

        with scope as connection:
            self.assertIs(connection, self.session)
            self.session.retrieve.assert_not_called()
            self.session.close.assert_not_called()

        with provider.connect() as connection:
            self.assertIs(connection, next_session)

        expected = call(
            "cas.example.invalid",
            port=55232,
            username=self.config.username,
            password=PASSWORD,
            protocol="https",
            path="/@route,blue/cas",
            ssl_ca_list=str(self.input_root / "security/pems/synthetic.pem"),
        )
        self.assertEqual(self.constructor.call_args_list, [expected, expected])
        for session in (self.session, next_session):
            self.assertEqual(session.mock_calls, [END_SESSION, call.close()])

    def test_endpoint_without_port_or_path_uses_constructor_defaults(self) -> None:
        config = Config.create(self.config_values | {"VIYA_CAS_URL": "https://cas.example.invalid"})
        provider = self.factory.create(config, PASSWORD)

        with provider.connect():
            pass

        self.constructor.assert_called_once_with(
            "cas.example.invalid",
            port=None,
            username=config.username,
            password=PASSWORD,
            protocol="https",
            path="",
            ssl_ca_list=str(self.input_root / "security/pems/synthetic.pem"),
        )

    def test_rejects_missing_or_alternate_credentials_at_assembly(self) -> None:
        for password in ("", "authinfo={synthetic-secret}"):
            with self.subTest(password=password):
                with self.assertRaisesRegex(ValueError, "^Invalid CAS password input$"):
                    self.factory.create(self.config, password)
        self.constructor.assert_not_called()

    def test_cleans_up_and_propagates_the_callers_error(self) -> None:
        failure = RuntimeError("caller failed")
        provider = self.factory.create(self.config, PASSWORD)

        with self.assertRaises(RuntimeError) as caught:
            with provider.connect():
                raise failure

        self.assertIs(caught.exception, failure)
        self.assertEqual(self.session.mock_calls, [END_SESSION, call.close()])

    def test_reports_constructor_failure_with_a_sanitized_traceback(self) -> None:
        self.constructor.side_effect = RuntimeError(f"SDK rejected {PASSWORD}")
        provider = self.factory.create(self.config, PASSWORD)

        with self.assertRaisesRegex(ConnectionError, "^Unable to establish CAS session$"):
            try:
                with provider.connect():
                    self.fail("no session was returned")
            except ConnectionError as error:
                self.assertNotIn("synthetic-secret", traceback.format_exc())
                self.assertTrue(error.__suppress_context__)
                raise

        self.assertEqual(self.session.mock_calls, [])

    def test_closes_session_when_end_action_raises_or_returns_nonzero_severity(self) -> None:
        for end_raises in (False, True):
            with self.subTest(end_raises=end_raises):
                session = make_session()
                session.retrieve.return_value.severity = 2
                if end_raises:
                    session.retrieve.side_effect = RuntimeError(f"SDK rejected {PASSWORD}")
                self.constructor.return_value = session
                provider = self.factory.create(self.config, PASSWORD)

                with self.assertRaisesRegex(ConnectionError, "^Unable to clean up CAS session$"):
                    try:
                        with provider.connect():
                            pass
                    except ConnectionError:
                        self.assertNotIn("synthetic-secret", traceback.format_exc())
                        raise

                self.assertEqual(session.mock_calls, [END_SESSION, call.close()])

    def test_reports_close_failure_with_a_sanitized_traceback(self) -> None:
        self.session.close.side_effect = RuntimeError(f"SDK rejected {PASSWORD}")
        provider = self.factory.create(self.config, PASSWORD)

        with self.assertRaisesRegex(ConnectionError, "^Unable to clean up CAS session$"):
            try:
                with provider.connect():
                    pass
            except ConnectionError:
                self.assertNotIn("synthetic-secret", traceback.format_exc())
                raise

        self.assertEqual(self.session.mock_calls, [END_SESSION, call.close()])

    def test_preserves_callers_error_when_cleanup_also_fails(self) -> None:
        self.session.retrieve.side_effect = RuntimeError(f"SDK rejected {PASSWORD}")
        self.session.close.side_effect = RuntimeError(f"SDK rejected {PASSWORD}")
        failure = RuntimeError("caller failed")
        provider = self.factory.create(self.config, PASSWORD)

        with self.assertRaises(RuntimeError) as caught:
            try:
                with provider.connect():
                    raise failure
            except RuntimeError:
                self.assertNotIn("synthetic-secret", traceback.format_exc())
                raise

        self.assertIs(caught.exception, failure)
        self.assertEqual(failure.__notes__, ["Unable to clean up CAS session"])
        self.assertEqual(self.session.mock_calls, [END_SESSION, call.close()])
