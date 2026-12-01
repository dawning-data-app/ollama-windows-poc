"""Offline contract tests for the Viya Cron configuration pipeline."""

from dataclasses import FrozenInstanceError
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from viya_cron.integration.config.loader import Loader
from viya_cron.integration.config.models import Config
from viya_cron.integration.config.validator import Validator


VALID = {
    "VIYA_CAS_URL": "https://cas.example.invalid:55232/edge/cas",
    "VIYA_CAS_AUTH": "password",
    "VIYA_CAS_USER": "synthetic-user",
    "CAS_CLIENT_SSL_CA_LIST": "security/pems/synthetic.pem",
}


class LoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / ".env"

    def test_parses_assignments_without_interpolating_or_writing_environment(self) -> None:
        self.path.write_text(
            "\n# sample\nexport CAS_TEST = 'a=b' # comment\n"
            'MULTILINE="first\nsecond"\nESCAPED="first\\nsecond"\n'
            "REFERENCE=${CAS_TEST}\nEMPTY=\n",
            encoding="utf-8",
        )
        with patch.dict(os.environ, {"CAS_TEST": "from-process"}):
            environment = dict(os.environ)
            self.assertEqual(Loader.load(str(self.path)), {
                "CAS_TEST": "a=b",
                "MULTILINE": "first\nsecond",
                "ESCAPED": "first\nsecond",
                "REFERENCE": "${CAS_TEST}",
                "EMPTY": "",
            })
            self.assertEqual(dict(os.environ), environment)

    def test_rejects_malformed_bare_and_duplicate_assignments(self) -> None:
        for content in (
            'INVALID="synthetic-sensitive',
            "=synthetic-sensitive",
            "BARE_KEY",
            "TEST=one\nexport TEST=synthetic-sensitive",
        ):
            with self.subTest(content=content):
                self.path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError) as failure:
                    Loader.load(self.path)
                self.assertNotIn("synthetic-sensitive", str(failure.exception))

    def test_reports_read_and_decode_errors(self) -> None:
        with self.assertRaises(FileNotFoundError):
            Loader.load(self.path)
        self.path.write_bytes(b"TEST=synthetic-sensitive\xff")
        with self.assertRaisesRegex(ValueError, "^Configuration file must be UTF-8$") as failure:
            Loader.load(self.path)
        self.assertTrue(failure.exception.__suppress_context__)


class ValidatorTests(unittest.TestCase):
    def test_accepts_the_exact_schema_and_preserves_input(self) -> None:
        values = VALID.copy()
        self.assertIs(Validator.validate(values), True)
        self.assertEqual(values, VALID)
        self.assertIs(Validator.validate(VALID | {"VIYA_CAS_URL": "https://cas.example.invalid"}), True)

    def test_rejects_missing_extra_or_invalid_fields(self) -> None:
        for values in (
            {key: value for key, value in VALID.items() if key != "VIYA_CAS_USER"},
            VALID | {"VIYA_CAS_PASSWORD": "synthetic"},
            VALID | {"VIYA_CAS_USER": None},
            VALID | {"VIYA_CAS_USER": " \t"},
            VALID | {"VIYA_CAS_AUTH": "token"},
        ):
            with self.subTest(values=values):
                self.assertIs(Validator.validate(values), False)

    def test_rejects_invalid_urls(self) -> None:
        for url in (
            "http://cas.example.invalid", "https:///edge", "https://cas.example.invalid:",
            "https://cas.example.invalid:0", "https://cas.example.invalid:65536",
            "https://cas.example.invalid:port", "https://user@cas.example.invalid",
            "https://cas.example.invalid?", "https://cas.example.invalid#",
            "https://one.example.invalid,two.example.invalid",
            "https://cas.example.invalid/with space",
            "https://cas.example.invalid/\x00", "https://cas.example.invalid/\\edge",
            "https://[::1]extra",
        ):
            with self.subTest(url=url):
                self.assertIs(Validator.validate(VALID | {"VIYA_CAS_URL": url}), False)

    def test_rejects_invalid_hostnames(self) -> None:
        for host in (
            "${CAS_HOST}", '"cas".example.invalid', "cas_name.example.invalid",
            "cas..example.invalid", "-cas.example.invalid", "cas-.example.invalid",
            f"{'a' * 64}.example.invalid",
        ):
            with self.subTest(host=host):
                self.assertIs(
                    Validator.validate(VALID | {"VIYA_CAS_URL": f"https://{host}:55232"}),
                    False,
                )

    def test_accepts_dns_names_and_ip_literals(self) -> None:
        for host in ("cas-1.example.invalid.", "café.example.invalid", "192.0.2.1", "[2001:db8::1]"):
            with self.subTest(host=host):
                self.assertIs(
                    Validator.validate(VALID | {"VIYA_CAS_URL": f"https://{host}:55232"}),
                    True,
                )

    def test_rejects_rooted_paths_and_parent_segments_on_either_platform(self) -> None:
        for ca_path in (
            "/pems/ca.pem", r"\pems\ca.pem", r"C:\pems\ca.pem", "C:ca.pem",
            r"\\host\share\ca.pem", "pems/../ca.pem", r"pems\..\ca.pem", "pems/\x00",
        ):
            with self.subTest(ca_path=ca_path):
                self.assertIs(Validator.validate(VALID | {"CAS_CLIENT_SSL_CA_LIST": ca_path}), False)


class ConfigTests(unittest.TestCase):
    def test_load_and_create_preserve_config_fields_and_take_a_snapshot(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("".join(f"{key}={value}\n" for key, value in VALID.items()), encoding="utf-8")
            config = Config.create(Loader.load(path))

        self.assertEqual(config.cas_url, VALID["VIYA_CAS_URL"])
        self.assertEqual(config.auth_mode, VALID["VIYA_CAS_AUTH"])
        self.assertEqual(config.username, VALID["VIYA_CAS_USER"])
        self.assertEqual(config.ca_path, VALID["CAS_CLIENT_SSL_CA_LIST"])

        values = VALID.copy()
        snapshot = Config.create(values)
        values["VIYA_CAS_USER"] = "changed"
        self.assertEqual(snapshot, config)
        with self.assertRaises(FrozenInstanceError):
            snapshot.username = "changed"

    def test_create_rejects_invalid_input_directly(self) -> None:
        with self.assertRaisesRegex(ValueError, "^Invalid CAS configuration$"):
            Config.create(VALID | {"VIYA_CAS_URL": "synthetic-sensitive"})

    def test_create_preserves_at_and_comma_in_proxy_path(self) -> None:
        url = "https://cas.example.invalid:55232/tenant@east,west/cas"
        self.assertEqual(Config.create(VALID | {"VIYA_CAS_URL": url}).cas_url, url)
