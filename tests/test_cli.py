"""Unit tests for the unified CLI and JSON output."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import _load  # noqa: F401
from grapk_lib.cli import main
from grapk_lib.engines.apkeep import ApkeepAdapter
from grapk_lib.engines.goopdl import GoopdlAdapter
from grapk_lib.models import ProcessOutput


class TestCLI(unittest.TestCase):
    def test_doctor_json_with_mocked_binaries(self) -> None:
        def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
            exe = argv[0]
            if "goopdl" in exe:
                if "--version" in argv:
                    return ProcessOutput(argv, 0, "goopdl 2.0.4", "")
                if "--help" in argv:
                    return ProcessOutput(argv, 0, "Usage: goopdl", "")
                if "auth" in argv:
                    return ProcessOutput(argv, 0, "Mode    : anonymous (token dispenser)\n", "")
            if "apkeep" in exe:
                if "--version" in argv:
                    return ProcessOutput(argv, 0, "apkeep 1.0.0", "")
                if "--help" in argv:
                    return ProcessOutput(argv, 0, "[possible values: apk-pure, google-play, f-droid]", "")
            return ProcessOutput(argv, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(
                    ["doctor", "--output", tmp, "--json"],
                    goopdl=GoopdlAdapter(binary="/usr/local/bin/goopdl", runner=fake_runner),
                    apkeep=ApkeepAdapter(binary="/usr/local/bin/apkeep", runner=fake_runner),
                )
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["tool"], "Grapk")
            self.assertEqual(payload["command"], "doctor")
            self.assertTrue(payload["healthy"])
            self.assertEqual(payload["engines"]["goopdl"]["version"], "2.0.4")
            self.assertEqual(payload["engines"]["apkeep"]["version"], "1.0.0")

    def test_apkpure_without_ack_returns_error_json(self) -> None:
        def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
            return ProcessOutput(argv, 0, "[possible values: apk-pure, f-droid]", "")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(
                ["download", "com.example.app", "--source", "apk-pure", "--json"],
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=ApkeepAdapter(binary="/usr/bin/apkeep", runner=fake_runner),
            )
        self.assertEqual(rc, 2)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["status"], "error")
        self.assertIn("APKPure", payload["error"])

    def test_search_json_routing(self) -> None:
        table = "│ 1 │ Spotify │ com.spotify.music │\n"

        def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
            if "apkeep" in argv[0]:
                return ProcessOutput(argv, 0, "[possible values: apk-pure, f-droid]", "")
            return ProcessOutput(argv, 0, table, "")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(
                ["search", "Spotify", "--json"],
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=ApkeepAdapter(binary="/usr/bin/apkeep", runner=fake_runner),
            )
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["engine"], "goopdl")
        self.assertEqual(payload["results"][0]["package_id"], "com.spotify.music")


if __name__ == "__main__":
    unittest.main()
