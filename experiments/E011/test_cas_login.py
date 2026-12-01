"""Offline checks for the E011 probe. Test inputs are synthetic."""

import getpass
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import warnings

import requests

from cas_login import (
    PreflightError, ProbeError, Settings, cas_url, guarded_request,
    load_settings, read_password, run_session,
)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.ca_file = self.root / 'security' / 'pems' / 'ca.pem'
        self.ca_file.parent.mkdir(parents=True)
        self.ca_file.touch()
        self.config_file = self.root / 'config' / '.env'
        self.config_file.parent.mkdir()
        self.config = (
            'VIYA_CAS_URL="https://example.invalid:8443/edge/cas-http/"\n'
            'VIYA_CAS_AUTH=password\n'
            'VIYA_CAS_USER=offline-account\n'
            'CAS_CLIENT_SSL_CA_LIST=security/pems/ca.pem\n'
        )

    def test_https_defaults_to_443_and_keeps_the_ingress_prefix(self):
        self.assertEqual(cas_url('https://example.invalid'), 'https://example.invalid:443/')
        self.assertEqual(
            cas_url('https://example.invalid:8443/edge/cas-http'),
            'https://example.invalid:8443/edge/cas-http/',
        )

    def test_refuses_ambiguous_or_unencrypted_endpoint(self):
        for url in (
            'http://example.invalid:80', 'https://example.invalid:5570,other.invalid',
            'https://account@example.invalid', 'https://example.invalid/?flag=true',
            'https://example.invalid/#fragment', 'https://example.invalid:65536',
        ):
            with self.subTest(url=url), self.assertRaisesRegex(PreflightError, 'invalid_https_url'):
                cas_url(url)

    def test_resolves_ca_from_the_explicit_input_root(self):
        self.config_file.write_text(self.config)
        with patch('cas_login.ssl.SSLContext') as context:
            settings = load_settings(self.root)
        context.return_value.load_verify_locations.assert_called_once_with(cafile=str(self.ca_file))
        self.assertEqual(settings.ca_file, self.ca_file)
        self.assertEqual(settings.user, 'offline-account')

    def test_reads_moved_poc_config_without_changing_the_ca_root(self):
        config_file = self.root / 'poc' / 'viya-cron' / 'config' / '.env'
        config_file.parent.mkdir(parents=True)
        config_file.write_text(self.config)
        with patch('cas_login.ssl.SSLContext'):
            settings = load_settings(self.root)
        self.assertEqual(settings.ca_file, self.ca_file)
        self.assertEqual(settings.user, 'offline-account')

    def test_refuses_ca_symlink_outside_the_allowed_directory(self):
        self.config_file.write_text(self.config)
        outside = self.root / 'outside.pem'
        outside.touch()
        self.ca_file.unlink()
        self.ca_file.symlink_to(outside)
        with self.assertRaisesRegex(PreflightError, 'ca_outside_pem_directory'):
            load_settings(self.root)

    def test_refuses_unparseable_ca(self):
        self.config_file.write_text(self.config)
        with self.assertRaisesRegex(PreflightError, 'ca_unreadable_or_invalid'):
            load_settings(self.root)

    def test_refuses_missing_duplicate_password_and_alternate_auth_fields(self):
        for config, reason in (
            (self.config.replace('VIYA_CAS_USER=offline-account', 'VIYA_CAS_USER='), 'missing_config_value'),
            (self.config + 'VIYA_CAS_USER=other-account\n', 'invalid_config_field'),
            (self.config + 'VIYA_CAS_PASSWORD=synthetic\n', 'invalid_config_field'),
            (self.config.replace('AUTH=password', 'AUTH=token'), 'unsupported_auth_mode'),
        ):
            self.config_file.write_text(config)
            with self.subTest(reason=reason), self.assertRaisesRegex(PreflightError, reason):
                load_settings(self.root)

    def test_no_terminal_never_calls_password_reader(self):
        with patch('cas_login.sys.stdin.isatty', return_value=False), patch('cas_login.getpass.getpass') as prompt:
            with self.assertRaisesRegex(PreflightError, 'hidden_terminal_required'):
                read_password()
        prompt.assert_not_called()

    def test_getpass_warning_aborts_before_plaintext_fallback(self):
        def warns(_prompt):
            warnings.warn('fallback', getpass.GetPassWarning)
            self.fail('Must stop before reading a visible password')

        with patch('cas_login.sys.stdin.isatty', return_value=True), patch('cas_login.getpass.getpass', warns):
            with self.assertRaisesRegex(PreflightError, 'hidden_input_unavailable'):
                read_password()


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings('https://example.invalid:443/proxy/', 'offline-account', Path('/ca.pem'))
        self.certificate_url = self.settings.url + 'cas/sessions'

    def test_transport_disables_redirects_and_pins_ca_even_with_inherited_settings(self):
        transport = Mock(return_value=SimpleNamespace(status_code=200))
        send = guarded_request(transport, requests, self.settings)
        send('session', 'PUT', self.certificate_url, allow_redirects=True, verify=False)
        transport.assert_called_once_with(
            'session', 'PUT', self.certificate_url, allow_redirects=False,
            verify='/ca.pem', timeout=(8, 12),
        )

    def test_transport_rejects_redirects_and_auth_errors(self):
        for status, reason in ((302, 'redirect_refused'), (401, 'http_401'), (403, 'http_403')):
            transport = Mock(return_value=SimpleNamespace(status_code=status))
            send = guarded_request(transport, requests, self.settings)
            with self.subTest(status=status), self.assertRaisesRegex(ProbeError, reason):
                send('session', 'PUT', self.certificate_url)
            transport.assert_called_once()

    def test_transport_rejects_other_hosts_ports_and_prefixes(self):
        transport = Mock()
        send = guarded_request(transport, requests, self.settings)
        for url in (
            'https://other.invalid/proxy/cas/sessions', 'https://example.invalid:8443/proxy/cas/sessions',
            'https://example.invalid/cas/sessions',
        ):
            with self.subTest(url=url), self.assertRaisesRegex(ProbeError, 'unexpected_request_target'):
                send('session', 'PUT', url)
        transport.assert_not_called()

    def test_same_session_success_then_cleanup(self):
        evidence = {}
        cas = Mock()
        conn = cas.return_value
        conn._session = 'synthetic-session-id'
        conn.builtins.serverStatus.return_value = SimpleNamespace(session=conn._session, severity=0)
        conn.retrieve.return_value = SimpleNamespace(severity=0)
        run_session(cas, self.settings, 'synthetic-secret', lambda **update: evidence.update(update), Mock())
        cas.assert_called_once_with(
            self.settings.url, username=self.settings.user, password='synthetic-secret',
            protocol='https', ssl_ca_list='/ca.pem',
        )
        conn.retrieve.assert_called_once_with('session.endsession', _messagelevel='error', _apptag='UI')
        conn.close.assert_called_once_with()
        self.assertEqual(evidence, {
            'status': 'success', 'session': 'created', 'action_severity': 0,
            'reason': None, 'cleanup': 'confirmed',
        })

    def test_session_mismatch_and_cleanup_error_have_sanitized_evidence(self):
        evidence = {}
        cas = Mock()
        conn = cas.return_value
        conn._session = 'synthetic-session-id'
        conn.builtins.serverStatus.return_value = SimpleNamespace(session='unexpected-id', severity=0)
        conn.retrieve.side_effect = RuntimeError('raw sensitive server detail')
        run_session(cas, self.settings, 'synthetic-secret', lambda **update: evidence.update(update), Mock())
        conn.close.assert_called_once_with()
        self.assertEqual(evidence, {
            'status': 'indeterminate', 'session': 'created',
            'reason': 'session_mismatch', 'cleanup': 'unconfirmed',
        })

    def test_login_error_does_not_expose_exception_or_start_action(self):
        evidence = {}
        cas = Mock(side_effect=RuntimeError('raw sensitive server detail'))
        run_session(cas, self.settings, 'synthetic-secret', lambda **update: evidence.update(update), Mock())
        self.assertEqual(evidence, {
            'status': 'indeterminate', 'session': 'unconfirmed',
            'cleanup': 'unconfirmed', 'reason': 'cas_error',
        })


if __name__ == '__main__':
    unittest.main()
