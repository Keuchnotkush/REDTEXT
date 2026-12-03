"""Security tests for the RoE generation gate (issue #36).

The gate is a *workflow* control, not abuse prevention (GPLv3 — strippable).
These tests pin the behaviour that matters for an authorized operator: with no
valid RoE, generation refuses and produces no scenario.
"""

import json
import os
import tempfile
import unittest
from io import StringIO
from unittest.mock import patch

from redtext_generator.__main__ import main
from redtext_generator.engagement.gate import (
    ROE_ENV_VAR,
    RoEGateError,
    load_authorized_roe,
)

from .roe_fixtures import valid_roe, write_valid_roe


class _Args:
    """Minimal args stand-in carrying a ``roe`` attribute."""

    def __init__(self, roe=None):
        self.roe = roe


def _run_cli(argv):
    """Run main() with argv, returning (exit_code, stdout, stderr).

    exit_code is None when main() returns without calling sys.exit.
    """
    out, err = StringIO(), StringIO()
    code = None
    with patch("sys.argv", argv):
        with patch("sys.stdout", out), patch("sys.stderr", err):
            try:
                main()
            except SystemExit as exc:
                code = exc.code
    return code, out.getvalue(), err.getvalue()


class TestGateUnit(unittest.TestCase):
    """load_authorized_roe() — the gate's decision function."""

    def setUp(self):
        # Ensure no ambient RoE leaks in from the environment.
        self._env = patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop(ROE_ENV_VAR, None)

    def tearDown(self):
        self._env.stop()

    def test_no_roe_supplied_raises(self):
        with self.assertRaises(RoEGateError):
            load_authorized_roe(_Args(roe=None))

    def test_missing_file_raises(self):
        with self.assertRaises(RoEGateError) as ctx:
            load_authorized_roe(_Args(roe="/nonexistent/roe.json"))
        self.assertIn("not found", str(ctx.exception))

    def test_malformed_json_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bad.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{not valid json")
            with self.assertRaises(RoEGateError) as ctx:
                load_authorized_roe(_Args(roe=path))
            self.assertIn("could not be parsed", str(ctx.exception))

    def test_invalid_roe_raises_and_lists_problems(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "roe.json")
            roe = valid_roe()
            roe.client_name = ""          # now invalid
            roe.authorized_signatories = []
            roe.save(path)
            with self.assertRaises(RoEGateError) as ctx:
                load_authorized_roe(_Args(roe=path))
            msg = str(ctx.exception)
            self.assertIn("client_name is required.", msg)
            self.assertIn("signatory is required.", msg)

    def test_valid_roe_returns_roe(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_valid_roe(os.path.join(d, "roe.json"))
            roe = load_authorized_roe(_Args(roe=path))
            self.assertTrue(roe.is_valid())
            self.assertEqual(roe.client_name, "Acme Corp")

    def test_env_var_is_a_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_valid_roe(os.path.join(d, "roe.json"))
            with patch.dict(os.environ, {ROE_ENV_VAR: path}):
                roe = load_authorized_roe(_Args(roe=None))
            self.assertEqual(roe.client_name, "Acme Corp")


class TestGateCLIRefusal(unittest.TestCase):
    """End-to-end: generation commands refuse without a valid RoE."""

    def setUp(self):
        self._env = patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop(ROE_ENV_VAR, None)

    def tearDown(self):
        self._env.stop()

    def test_phishing_without_roe_refuses(self):
        code, out, err = _run_cli(
            ["redtext-gen", "--no-banner", "--no-disclaimer", "phishing"]
        )
        self.assertEqual(code, 2)
        self.assertIn("refused", err.lower())
        # Nothing offensive was produced on stdout.
        self.assertNotIn("Subject", out)

    def test_full_without_roe_refuses(self):
        code, _out, err = _run_cli(
            ["redtext-gen", "--no-banner", "--no-disclaimer", "full"]
        )
        self.assertEqual(code, 2)
        self.assertIn("Rules of Engagement", err)

    def test_invalid_roe_file_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "roe.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"client_name": "x"}, f)  # missing required fields
            code, _out, err = _run_cli(
                ["redtext-gen", "--no-banner", "--no-disclaimer",
                 "phishing", "--roe", path]
            )
            self.assertEqual(code, 2)
            self.assertIn("refused", err.lower())

    def test_valid_roe_allows_generation(self):
        with tempfile.TemporaryDirectory() as d:
            path = write_valid_roe(os.path.join(d, "roe.json"))
            code, out, _err = _run_cli(
                ["redtext-gen", "--no-banner", "--no-disclaimer",
                 "phishing", "--roe", path]
            )
            self.assertIsNone(code)
            self.assertTrue(len(out) > 0)

    def test_expired_window_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "roe.json")
            roe = valid_roe()
            roe.windows = ["2020-01-01T00:00/2020-01-02T00:00"]  # long past
            roe.save(path)
            code, out, err = _run_cli(
                ["redtext-gen", "--no-banner", "--no-disclaimer",
                 "phishing", "--roe", path]
            )
            self.assertEqual(code, 2)
            self.assertIn("time window", err)
            self.assertNotIn("Subject", out)

    def test_out_of_scope_vector_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "roe.json")
            roe = valid_roe()
            roe.allowed_vectors = ["phishing"]  # vishing not authorized
            roe.save(path)
            code, out, err = _run_cli(
                ["redtext-gen", "--no-banner", "--no-disclaimer",
                 "vishing", "--roe", path]
            )
            self.assertEqual(code, 2)
            self.assertIn("not an allowed vector", err)
            self.assertNotIn("Subject", out)

    def test_in_scope_vector_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "roe.json")
            roe = valid_roe()
            roe.allowed_vectors = ["phishing"]
            roe.save(path)
            code, out, _err = _run_cli(
                ["redtext-gen", "--no-banner", "--no-disclaimer",
                 "phishing", "--roe", path]
            )
            self.assertIsNone(code)
            self.assertTrue(len(out) > 0)


if __name__ == "__main__":
    unittest.main()
