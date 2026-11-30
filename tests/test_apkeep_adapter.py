"""Unit tests for the apkeep adapter."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import _load  # noqa: F401
from _load import FIXTURES_DIR
from grapk_lib.engines.apkeep import ApkeepAdapter
from grapk_lib.models import (
    GrapkExecutionError,
    GrapkNotFoundError,
    GrapkSecurityError,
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


class TestApkeepAdapter(unittest.TestCase):
    def test_discover_sources_from_help(self) -> None:
        help_text = "  -d, --download-source <download_source> [default: apk-pure] [possible values: apk-pure, google-play, f-droid, huawei-app-gallery]"
        runner = FakeRunner([ProcessOutput(["apkeep"], 0, help_text, "")])
        adapter = ApkeepAdapter(binary="/opt/homebrew/bin/apkeep", runner=runner)
        sources = adapter.discover_sources()
        self.assertEqual(sources, ("apk-pure", "google-play", "f-droid", "huawei-app-gallery"))

    def test_fdroid_search_uses_official_api(self) -> None:
        payload = json.loads((FIXTURES_DIR / "fdroid_search.json").read_text(encoding="utf-8"))
        adapter = ApkeepAdapter(binary="/opt/homebrew/bin/apkeep", http_getter=lambda url, timeout=15: payload)
        res = adapter.search("Firefox", source="f-droid")
        self.assertTrue(res["supported"])
        self.assertEqual(res["results"][0]["package_id"], "org.mozilla.fennec_fdroid")

    def test_apkpure_search_honestly_reports_unsupported(self) -> None:
        adapter = ApkeepAdapter(binary="/opt/homebrew/bin/apkeep")
        res = adapter.search("VLC", source="apk-pure")
        self.assertFalse(res["supported"])
        self.assertEqual(res["results"], [])

    def test_fdroid_list_versions_uses_json_and_explicit_d(self) -> None:
        runner = FakeRunner(
            [
                ProcessOutput(
                    ["apkeep"],
                    0,
                    '{"source":"F-Droid","apps":{"org.mozilla.fennec_fdroid":{"available_versions":[{"version":"160.0.0"},{"version":"160.0.1"},{"version":"161.0.0"}]}}}',
                    "",
                )
            ]
        )
        adapter = ApkeepAdapter(binary="/opt/homebrew/bin/apkeep", runner=runner)
        versions = adapter.list_versions("org.mozilla.fennec_fdroid", source="f-droid")
        self.assertEqual([v["version_name"] for v in versions], ["161.0.0", "160.0.1", "160.0.0"])
        self.assertIn("-d", runner.calls[0])
        self.assertIn("f-droid", runner.calls[0])
        self.assertIn("output_format=json", ",".join(runner.calls[0]))

    def test_apkeep_rust_panic_tls_mismatch_mapped_cleanly(self) -> None:
        panic_stderr = (
            "thread 'main' (672369) panicked at src/download_sources/apkpure.rs:196:31:\n"
            "called `Result::unwrap()` on an `Err` value: reqwest::Error { kind: Request, "
            'url: "https://api.pureapk.com/m/v3/cms/app_version?hl=en-US&package_name=org.videolan.vlc", '
            'source: hyper_util::client::legacy::Error(Connect, Error { code: -67602, message: "A host name mismatch has occurred." }) }\n'
            "note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace\n"
        )
        runner = FakeRunner([ProcessOutput(["apkeep"], 101, "Versions available for org.videolan.vlc on APKPure:\n", panic_stderr)])
        adapter = ApkeepAdapter(binary="/opt/homebrew/bin/apkeep", runner=runner)
        with self.assertRaises(GrapkExecutionError) as ctx:
            adapter.list_versions("org.videolan.vlc", source="apk-pure")
        self.assertIn("TLS/certificate error", str(ctx.exception))
        self.assertNotIn("RUST_BACKTRACE", str(ctx.exception))

    def test_apkpure_list_versions_does_not_require_acknowledge_dangers(self) -> None:
        runner = FakeRunner([ProcessOutput(["apkeep"], 0, "3.6.0\n3.5.4\n", "")])
        adapter = ApkeepAdapter(binary="/opt/homebrew/bin/apkeep", runner=runner)
        versions = adapter.list_versions("org.videolan.vlc", source="apk-pure")
        self.assertEqual([v["version_name"] for v in versions], ["3.6.0", "3.5.4"])
        self.assertNotIn("acknowledge_dangers=true", " ".join(runner.calls[0]))

    def test_arch_translation_and_tv_rejection(self) -> None:
        adapter = ApkeepAdapter(binary="/opt/homebrew/bin/apkeep")
        self.assertEqual(adapter.translate_arch("arm64"), "arm64-v8a")
        self.assertEqual(adapter.translate_arch("armv7"), "armeabi-v7a")
        with self.assertRaises(GrapkValidationError):
            adapter.translate_arch("tv")

    def test_download_builds_pkg_at_version_and_explicit_source(self) -> None:
        runner = FakeRunner([ProcessOutput(["apkeep"], 0, "Downloaded", "")])
        adapter = ApkeepAdapter(binary="/opt/homebrew/bin/apkeep", runner=runner)
        adapter.download(
            "org.mozilla.fennec_fdroid",
            source="f-droid",
            output_dir=Path("/tmp/out"),
            version="161.0.0",
            arch="arm64",
        )
        cmd = runner.calls[0]
        self.assertIn("org.mozilla.fennec_fdroid@161.0.0", cmd)
        self.assertIn("-d", cmd)
        self.assertIn("f-droid", cmd)
        self.assertIn("arch=arm64-v8a", ",".join(cmd))

    def test_google_play_apkeep_blocked_without_fallback_flag(self) -> None:
        adapter = ApkeepAdapter(binary="/opt/homebrew/bin/apkeep")
        with self.assertRaises(GrapkSecurityError):
            adapter.build_download_argv(
                "com.example.app",
                source="google-play",
                output_dir=Path("/tmp/out"),
                allow_google_play_fallback=False,
            )

    def test_404_error_mapped_to_not_found(self) -> None:
        runner = FakeRunner([ProcessOutput(["apkeep"], 1, "", "404 Not Found: package not found")])
        adapter = ApkeepAdapter(binary="/opt/homebrew/bin/apkeep", runner=runner)
        with self.assertRaises(GrapkNotFoundError):
            adapter.download(
                "com.missing.app",
                source="f-droid",
                output_dir=Path("/tmp/out"),
            )

    def test_auto_install_invokes_installer_when_missing(self) -> None:
        adapter = ApkeepAdapter(binary=None, runner=FakeRunner([]), auto_install=True)
        with unittest.mock.patch("grapk_lib.engines.apkeep.shutil.which", return_value=None):
            with unittest.mock.patch("grapk_lib.engines.apkeep.find_managed_tool", return_value=None):
                with unittest.mock.patch(
                    "grapk_lib.engines.apkeep.ensure_tool_installed",
                    return_value="/tmp/tools/apkeep/1.0.0/apkeep",
                ) as ens:
                    exe = adapter.require_binary()
        self.assertEqual(exe, "/tmp/tools/apkeep/1.0.0/apkeep")
        ens.assert_called_once()


if __name__ == "__main__":
    unittest.main()
