"""Unit tests for the goopdl adapter."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import _load  # noqa: F401
from _load import FIXTURES_DIR
from grapk_lib.engines.goopdl import GoopdlAdapter
from grapk_lib.models import (
    GrapkAuthError,
    GrapkDependencyError,
    GrapkIntegrityError,
    GrapkNotFoundError,
    GrapkRateLimitError,
    GrapkValidationError,
    ProcessOutput,
)


class FakeRunner:
    def __init__(self, responses: list[ProcessOutput]) -> None:
        self.responses = list(responses)
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], **kwargs: object) -> ProcessOutput:
        self.calls.append(list(argv))
        return self.responses.pop(0)


class TestGoopdlAdapter(unittest.TestCase):
    def test_missing_binary_raises_dependency_error(self) -> None:
        adapter = GoopdlAdapter(binary=None, runner=FakeRunner([]), auto_install=False)
        with unittest.mock.patch("grapk_lib.engines.goopdl.shutil.which", return_value=None):
            with unittest.mock.patch("grapk_lib.engines.goopdl.find_managed_tool", return_value=None):
                with self.assertRaises(GrapkDependencyError):
                    adapter.require_binary()

    def test_auto_install_invokes_installer_when_missing(self) -> None:
        adapter = GoopdlAdapter(binary=None, runner=FakeRunner([]), auto_install=True)
        with unittest.mock.patch("grapk_lib.engines.goopdl.shutil.which", return_value=None):
            with unittest.mock.patch("grapk_lib.engines.goopdl.find_managed_tool", return_value=None):
                with unittest.mock.patch(
                    "grapk_lib.engines.goopdl.ensure_tool_installed",
                    return_value="/tmp/tools/goopdl/2.0.4/goopdl",
                ) as ens:
                    exe = adapter.require_binary()
        self.assertEqual(exe, "/tmp/tools/goopdl/2.0.4/goopdl")
        ens.assert_called_once()

    def test_search_parses_rich_table(self) -> None:
        table = (
            "┏━━━━┳━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━┓\n"
            "┃ #  ┃ Title   ┃ Package           ┃\n"
            "┡━━━━╇━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━┩\n"
            "│ 1  │ Spotify │ com.spotify.music │\n"
            "└────┴─────────┴───────────────────┘\n"
        )
        runner = FakeRunner([ProcessOutput(["goopdl"], 0, table, "")])
        adapter = GoopdlAdapter(binary="/usr/bin/goopdl", runner=runner)
        results = adapter.search("Spotify", limit=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["package_id"], "com.spotify.music")
        self.assertIn("--limit", runner.calls[0])

    def test_info_raw_json(self) -> None:
        raw = (FIXTURES_DIR / "goopdl_info_raw.json").read_text(encoding="utf-8")
        runner = FakeRunner([ProcessOutput(["goopdl"], 0, raw, "")])
        adapter = GoopdlAdapter(binary="/usr/bin/goopdl", runner=runner)
        info = adapter.info("com.example.demo")
        self.assertEqual(info["name"], "Demo App")
        self.assertEqual(info["version_code"], "65")
        self.assertEqual(info["version_name"], "1.19.0")
        self.assertIn("--raw", runner.calls[0])

    def test_info_raw_parse_app_item_flat_json(self) -> None:
        flat_raw = json.dumps(
            {
                "package_name": "com.yurani.fuelmeter",
                "title": "Fuelmeter - AI Fuel Tracker",
                "developer": "Yurani",
                "version": "1.1.6",
                "rating_display": "4.8",
                "downloads_bucket": "10,000+",
                "url": "https://play.google.com/store/apps/details?id=com.yurani.fuelmeter",
            }
        )
        runner = FakeRunner([ProcessOutput(["goopdl"], 0, flat_raw, "")])
        adapter = GoopdlAdapter(binary="/usr/bin/goopdl", runner=runner)
        info = adapter.info("com.yurani.fuelmeter")
        self.assertEqual(info["name"], "Fuelmeter - AI Fuel Tracker")
        self.assertEqual(info["version_name"], "1.1.6")
        self.assertEqual(info["rating"], "4.8")
        self.assertEqual(info["downloads"], "10,000+")

    def test_info_raw_with_pool_prefix_lines_and_empty_not_found(self) -> None:
        prefixed = (
            "  Pool [default]: 3/5 valid — fetching 2 more...\n"
            "  Authenticated with profile: Google Pixel 9a\n"
            '{"package_name": "org.localsend.localsend_app", "title": "LocalSend", "version": "1.19.0"}\n'
        )
        runner = FakeRunner([ProcessOutput(["goopdl"], 0, prefixed, "")])
        adapter = GoopdlAdapter(binary="/usr/bin/goopdl", runner=runner)
        info = adapter.info("org.localsend.localsend_app")
        self.assertEqual(info["name"], "LocalSend")
        self.assertEqual(info["version_name"], "1.19.0")

        runner_empty = FakeRunner([ProcessOutput(["goopdl"], 0, "{}\n", "")])
        adapter_empty = GoopdlAdapter(binary="/usr/bin/goopdl", runner=runner_empty)
        with self.assertRaises(GrapkNotFoundError):
            adapter_empty.info("com.nonexistent.fakeapp")

    def test_inspect_delivery_json(self) -> None:
        raw = (FIXTURES_DIR / "goopdl_inspect_delivery.json").read_text(encoding="utf-8")
        runner = FakeRunner([ProcessOutput(["goopdl"], 0, raw, "")])
        adapter = GoopdlAdapter(binary="/usr/bin/goopdl", runner=runner)
        res = adapter.inspect_delivery("com.example.demo", version_code=65, arch="arm64")
        self.assertFalse(res["architecture_mismatch"])
        self.assertEqual(res["delivered_abis"], ["arm64-v8a"])

    def test_download_command_defaults_splits_and_integrity_manifest(self) -> None:
        adapter = GoopdlAdapter(binary="/usr/bin/goopdl", runner=FakeRunner([]))
        argv = adapter.build_download_argv(
            "com.spotify.music",
            output_dir=Path("/tmp/out"),
            arch="tv",
            version="123456",
            splits=True,
            extras=True,
            integrity_manifest_path=Path("/tmp/out/integrity.json"),
        )
        self.assertEqual(argv[0:3], ["/usr/bin/goopdl", "download", "com.spotify.music"])
        self.assertIn("--splits", argv)
        self.assertIn("--extras", argv)
        self.assertIn("tv", argv)
        self.assertIn("123456", argv)
        self.assertIn("--integrity-manifest", argv)

    def test_fast_download_rejects_version(self) -> None:
        adapter = GoopdlAdapter(binary="/usr/bin/goopdl", runner=FakeRunner([]))
        with self.assertRaises(GrapkValidationError):
            adapter.build_download_argv(
                "com.spotify.music",
                output_dir=Path("/tmp/out"),
                version="123",
                fast=True,
            )

    def test_exit_code_mapping(self) -> None:
        for code, exc_cls, stderr in [
            (2, GrapkValidationError, "bad param"),
            (3, GrapkAuthError, "Token pool is busy (another goopdl process holds the lock)"),
            (4, GrapkNotFoundError, "Version unavailable"),
            (5, GrapkRateLimitError, "429 Too Many Requests"),
            (1, GrapkIntegrityError, "Integrity check failed: digest mismatch"),
        ]:
            runner = FakeRunner([ProcessOutput(["goopdl"], code, "", stderr)])
            adapter = GoopdlAdapter(binary="/usr/bin/goopdl", runner=runner)
            with self.assertRaises(exc_cls):
                adapter.download("com.example.demo", output_dir=Path("/tmp/out"))

    def test_auth_status_never_exposes_tokens(self) -> None:
        runner = FakeRunner(
            [
                ProcessOutput(
                    ["goopdl"],
                    0,
                    "Mode    : anonymous (token dispenser)\nAccount : user@example.com\n",
                    "",
                )
            ]
        )
        adapter = GoopdlAdapter(binary="/usr/bin/goopdl", runner=runner)
        status = adapter.auth_status()
        self.assertEqual(status["mode"], "anonymous (token dispenser)")
        self.assertNotIn("user@example.com", json.dumps(status))


if __name__ == "__main__":
    unittest.main()
