"""Tests for CLI argument parsing and command dispatch."""

import io
import os
import tempfile
import unittest
from io import StringIO
from unittest.mock import patch

from redtext_generator.__main__ import main

from .roe_fixtures import write_valid_roe

# A valid RoE on disk, shared by the generation tests. Generation is gated on
# a valid RoE (#36), so every generating command below passes --roe ROE_PATH.
_ROE_DIR = None
ROE_PATH = None


def setUpModule():
    global _ROE_DIR, ROE_PATH
    _ROE_DIR = tempfile.mkdtemp()
    ROE_PATH = write_valid_roe(os.path.join(_ROE_DIR, "roe.json"))


def tearDownModule():
    if _ROE_DIR and os.path.isdir(_ROE_DIR):
        for f in os.listdir(_ROE_DIR):
            os.unlink(os.path.join(_ROE_DIR, f))
        os.rmdir(_ROE_DIR)


class TestCLIEncoding(unittest.TestCase):
    def test_banner_survives_legacy_codepage(self):
        # Simulate a stock Windows console: stdout backed by cp1252 with strict
        # errors. Without the UTF-8 reconfigure in main(), printing the banner
        # (box-drawing/block characters) would raise UnicodeEncodeError.
        legacy = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        with patch("sys.argv", ["redtext-gen", "list"]):
            with patch("sys.stdout", legacy):
                main()  # must not raise UnicodeEncodeError


class TestCLINoArgs(unittest.TestCase):
    def test_no_args_exits(self):
        with patch("sys.argv", ["redtext-gen"]):
            with patch("sys.stdout", new_callable=StringIO):
                with self.assertRaises(SystemExit) as ctx:
                    main()
                self.assertEqual(ctx.exception.code, 0)


class TestCLIListCommand(unittest.TestCase):
    def test_list_runs(self):
        with patch("sys.argv", ["redtext-gen", "list"]):
            with patch("sys.stdout", new_callable=StringIO):
                main()  # should not raise


class TestCLIPhishingCommand(unittest.TestCase):
    def test_default_phishing(self):
        with patch("sys.argv", ["redtext-gen", "--no-banner", "--no-disclaimer",
                                "phishing", "--roe", ROE_PATH]):
            with patch("sys.stdout", new_callable=StringIO) as mock_out:
                main()
            output = mock_out.getvalue()
            self.assertTrue(len(output) > 0)

    def test_phishing_with_options(self):
        with patch("sys.argv", [
            "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
            "--roe", ROE_PATH,
            "--industry", "finance",
            "--urgency", "high",
            "--persona", "executive",
            "--company", "TestBank",
        ]):
            with patch("sys.stdout", new_callable=StringIO) as mock_out:
                main()
            output = mock_out.getvalue()
            self.assertTrue(len(output) > 0)


class TestCLIVishingCommand(unittest.TestCase):
    def test_default_vishing(self):
        with patch("sys.argv", ["redtext-gen", "--no-banner", "--no-disclaimer",
                                "vishing", "--roe", ROE_PATH]):
            with patch("sys.stdout", new_callable=StringIO):
                main()


class TestCLIPhysicalCommand(unittest.TestCase):
    def test_default_physical(self):
        with patch("sys.argv", ["redtext-gen", "--no-banner", "--no-disclaimer",
                                "physical", "--roe", ROE_PATH]):
            with patch("sys.stdout", new_callable=StringIO):
                main()


class TestCLIFullCommand(unittest.TestCase):
    def test_default_full(self):
        with patch("sys.argv", ["redtext-gen", "--no-banner", "--no-disclaimer",
                                "full", "--roe", ROE_PATH]):
            with patch("sys.stdout", new_callable=StringIO):
                main()


class TestCLISeedReproducibility(unittest.TestCase):
    def test_seed_produces_same_output(self):
        outputs = []
        for _ in range(2):
            with patch("sys.argv", [
                "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
                "--roe", ROE_PATH,
                "--seed", "12345",
            ]):
                with patch("sys.stdout", new_callable=StringIO) as mock_out:
                    main()
                outputs.append(mock_out.getvalue())
        self.assertEqual(outputs[0], outputs[1])


if __name__ == "__main__":
    unittest.main()
