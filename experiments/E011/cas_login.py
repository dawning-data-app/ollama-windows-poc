"""Probe one SAS Viya CAS HTTPS endpoint using the E011 virtual environment."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import getpass
import json
from multiprocessing import get_context
import os
from pathlib import Path
import platform
import re
import signal
import ssl
import sys
import time
from unittest.mock import patch
from urllib.parse import urlsplit, urlunsplit
import warnings


CHECKOUT = Path(__file__).resolve().parents[2]
CONFIG_KEYS = {'VIYA_CAS_URL', 'VIYA_CAS_AUTH', 'VIYA_CAS_USER', 'CAS_CLIENT_SSL_CA_LIST'}
PROBE_SECONDS = 60
CLEANUP_SECONDS = 10


class PreflightError(Exception):
    """Report a fixed reason before any request can be sent."""


class ProbeError(BaseException):
    """Stop at a transport error even if SWAT would retry the request."""


@dataclass(frozen=True)
class Settings:
    url: str
    user: str
    ca_file: Path


def cas_url(value):
    try:
        url = urlsplit(value)
        port = url.port
        if port is None:
            port = 443
    except ValueError:
        raise PreflightError('invalid_https_url') from None
    if (
        url.scheme != 'https'
        or not url.hostname
        or not re.fullmatch(r'[A-Za-z0-9.-]+', url.hostname)
        or not port
        or any(char.isspace() or char in ',@?#\\' for char in value)
    ):
        raise PreflightError('invalid_https_url')
    path = url.path.rstrip('/') + '/'
    return urlunsplit(('https', f'{url.hostname}:{port}', path, '', ''))


def load_settings(input_root):
    try:
        root = input_root.resolve()
        try:
            config = (root / 'config' / '.env').read_text(encoding='utf-8')
        except FileNotFoundError:
            config = (root / 'poc' / 'viya-cron' / 'config' / '.env').read_text(encoding='utf-8')
    except (OSError, RuntimeError, UnicodeError):
        raise PreflightError('config_unreadable') from None

    values = {}
    for line in config.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        key, separator, value = line.partition('=')
        key = key.strip()
        if not separator or key not in CONFIG_KEYS or key in values:
            raise PreflightError('invalid_config_field')
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value

    if values.keys() != CONFIG_KEYS or not all(values.values()):
        raise PreflightError('missing_config_value')
    if values['VIYA_CAS_AUTH'] != 'password':
        raise PreflightError('unsupported_auth_mode')

    endpoint = cas_url(values['VIYA_CAS_URL'])
    try:
        ca_file = (root / values['CAS_CLIENT_SSL_CA_LIST']).resolve(strict=True)
        if not ca_file.is_relative_to(root / 'security' / 'pems') or not ca_file.is_file():
            raise PreflightError('ca_outside_pem_directory')
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cafile=str(ca_file))
    except (OSError, RuntimeError, ValueError):
        raise PreflightError('ca_unreadable_or_invalid') from None
    return Settings(endpoint, values['VIYA_CAS_USER'], ca_file)


def read_password():
    if not sys.stdin.isatty():
        raise PreflightError('hidden_terminal_required')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            password = getpass.getpass('SAS Viya password: ')
    except (getpass.GetPassWarning, EOFError, OSError, KeyboardInterrupt):
        raise PreflightError('hidden_input_unavailable') from None
    if not password or password.startswith('authinfo={'):
        raise PreflightError('invalid_password_input')
    return password


def guarded_request(request, requests, settings):
    endpoint = urlsplit(settings.url)

    def send(session, method, url, **kwargs):
        target = urlsplit(url)
        if (
            target.scheme != endpoint.scheme
            or target.hostname != endpoint.hostname
            or (target.port or 443) != endpoint.port
            or not target.path.startswith(endpoint.path + 'cas/')
            or target.username is not None
        ):
            raise ProbeError('unexpected_request_target')
        try:
            response = request(
                session, method, url, **(kwargs | {
                    'allow_redirects': False,
                    'verify': str(settings.ca_file),
                    'timeout': (8, 12),
                })
            )
        except requests.exceptions.SSLError:
            raise ProbeError('tls_verification_failed') from None
        except requests.exceptions.Timeout:
            raise ProbeError('request_timeout') from None
        except requests.exceptions.RequestException:
            raise ProbeError('request_unavailable') from None
        if 300 <= response.status_code < 400:
            raise ProbeError('redirect_refused')
        if response.status_code in (401, 403):
            raise ProbeError(f'http_{response.status_code}')
        if response.status_code >= 400:
            raise ProbeError('http_error')
        return response

    return send


def run_session(cas, settings, password, report, start_cleanup):
    connection = None
    report(status='indeterminate', session='unconfirmed', cleanup='unconfirmed')
    try:
        connection = cas(
            settings.url, username=settings.user, password=password,
            protocol='https', ssl_ca_list=str(settings.ca_file),
        )
        session_id = connection._session  # SWAT 1.17.2 populates this for a new session.
        if not session_id:
            raise ProbeError('missing_new_session')
        report(session='created')
        result = connection.builtins.serverStatus()
        if result.session != session_id:
            raise ProbeError('session_mismatch')
        if result.severity == 0:
            report(status='success', action_severity=0, reason=None)
        elif result.severity == 2:
            report(status='failure', action_severity=2, reason='action_rejected')
        else:
            report(reason='action_result_unconfirmed')
    except ProbeError as error:
        detail = {'reason': str(error)}
        if connection is not None and str(error) == 'http_403':
            detail['status'] = 'failure'
        report(**detail)
    except Exception:
        report(reason='cas_error')
    finally:
        start_cleanup()
        if connection is not None:
            cleanup = 'unconfirmed'
            try:
                result = connection.retrieve('session.endsession', _messagelevel='error', _apptag='UI')
                if result.severity == 0:
                    cleanup = 'confirmed'
            except (ProbeError, Exception):
                pass
            finally:
                try:
                    connection.close()
                except Exception:
                    cleanup = 'unconfirmed'
                report(cleanup=cleanup)


def deadline_expired(_signum, _frame):
    raise ProbeError('probe_deadline')


def probe_worker(settings, password, deadline, evidence):
    with open(os.devnull, 'wb', buffering=0) as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)

    def set_deadline(when):
        signal.setitimer(signal.ITIMER_REAL, max(0.001, when - time.monotonic()))

    signal.signal(signal.SIGALRM, deadline_expired)
    try:
        set_deadline(deadline - CLEANUP_SECONDS)
        for name in tuple(os.environ):
            if name.startswith(('CAS', 'SWAT', 'VIYA')) or name in {
                'SSLREQCERT', 'SSLCALISTLOC', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE',
                'SAS_TRUSTED_CA_CERTIFICATES_PEM_FILE',
            }:
                os.environ.pop(name)
        os.environ['NETRC'] = os.devnull
        import requests
        import swat

        evidence.send({'swat': swat.__version__})
        if swat.__version__ != '1.17.2':
            raise ProbeError('unexpected_swat_version')
        swat.set_option('cas.connection_retries', 1)
        request = guarded_request(requests.Session.request, requests, settings)
        with patch.object(requests.Session, 'request', request):
            run_session(
                swat.CAS, settings, password,
                lambda **data: evidence.send(data), lambda: set_deadline(deadline),
            )
    except ProbeError as error:
        evidence.send({'reason': str(error)})
    except Exception:
        evidence.send({'reason': 'probe_worker_unavailable'})
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        evidence.close()


def supervise(settings, password, deadline, evidence):
    context = get_context('spawn')
    reader, writer = context.Pipe(duplex=False)
    worker = context.Process(target=probe_worker, args=(settings, password, deadline, writer))
    try:
        worker.start()
    except (OSError, RuntimeError):
        reader.close()
        evidence['reason'] = 'probe_worker_unavailable'
        return
    finally:
        writer.close()

    try:
        while reader.poll(max(0, deadline - time.monotonic())):
            try:
                evidence.update(reader.recv())
            except EOFError:
                break
        worker.join(max(0, deadline - time.monotonic()))
        if worker.is_alive():
            evidence['reason'] = 'probe_deadline'
    except KeyboardInterrupt:
        evidence['reason'] = 'probe_interrupted'
    finally:
        if worker.is_alive():
            worker.kill()
        worker.join()
        reader.close()
        worker.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--local-input-root', type=Path, default=CHECKOUT)
    args = parser.parse_args()
    evidence = {
        'utc': datetime.now(timezone.utc).isoformat(), 'target': 'E011',
        'python': platform.python_version(), 'auth': 'password',
        'status': 'not_run', 'session': 'not_run', 'cleanup': 'not_run',
    }
    try:
        settings = load_settings(args.local_input_root)
        password = read_password()
    except PreflightError as error:
        evidence['reason'] = str(error)
    else:
        supervise(settings, password, time.monotonic() + PROBE_SECONDS, evidence)
    print(json.dumps(evidence, sort_keys=True))
    return {'success': 0, 'failure': 1, 'not_run': 2, 'indeterminate': 3}[evidence['status']]


if __name__ == '__main__':
    sys.exit(main())
