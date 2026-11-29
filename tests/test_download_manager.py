"""Unit tests for DownloadManager orchestration, bulk queue, retries, and cross-platform paths."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

import _load  # noqa: F401
from grapk_lib.download_manager import DownloadManager
from grapk_lib.engines.apkeep import ApkeepAdapter
from grapk_lib.engines.goopdl import GoopdlAdapter
from grapk_lib.models import ProcessOutput
from grapk_lib.process import safe_subdir_name


class TestDownloadManager(unittest.TestCase):
    def test_end_to_end_google_play_download_and_transient_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            attempts = {"download": 0}

            def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
                cmd = argv[1] if len(argv) > 1 else ""
                if cmd == "--help":
                    return ProcessOutput(argv, 0, "[possible values: apk-pure, google-play, f-droid]", "")
                if cmd == "info":
                    return ProcessOutput(
                        argv,
                        0,
                        json.dumps(
                            {
                                "docid": "org.localsend.localsend_app",
                                "title": "LocalSend",
                                "details": {"appDetails": {"versionCode": 65, "versionString": "1.19.0"}},
                            }
                        ),
                        "",
                    )
                if cmd == "download":
                    attempts["download"] += 1
                    if attempts["download"] == 1:
                        return ProcessOutput(argv, 1, "", "Network error: connection reset")
                    out_dir = Path(argv[argv.index("-o") + 1])
                    base = out_dir / "org.localsend.localsend_app-65.apk"
                    split = out_dir / "org.localsend.localsend_app-65-config.arm64_v8a.apk"
                    base.write_bytes(b"base")
                    split.write_bytes(b"split")
                    return ProcessOutput(
                        argv,
                        0,
                        f"adb install-multiple {base} {split}\nDownload complete!",
                        "",
                    )
                return ProcessOutput(argv, 0, "", "")

            dm = DownloadManager(
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=ApkeepAdapter(binary="/usr/bin/apkeep", runner=fake_runner),
                runner=fake_runner,
                retry_sleep_seconds=0.0,
            )
            with mock.patch("grapk_lib.verifier.find_android_tool", return_value=None):
                res = dm.download_single(
                    "org.localsend.localsend_app",
                    output_root=tmp,
                    packaging="bundle",
                )

            self.assertEqual(attempts["download"], 2)
            self.assertTrue(res.success)
            self.assertEqual(res.application_name, "LocalSend")
            self.assertEqual(res.version_code, "65")
            self.assertTrue((res.output_dir / "grapk-manifest.json").is_file())
            self.assertTrue(any(a.artifact_type == "bundle_apks" for a in res.artifacts))

    def test_version_extracted_from_flat_info_and_filename_without_aapt2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
                cmd = argv[1] if len(argv) > 1 else ""
                if cmd == "--help":
                    return ProcessOutput(argv, 0, "[possible values: apk-pure, f-droid]", "")
                if cmd == "info":
                    return ProcessOutput(
                        argv,
                        0,
                        json.dumps(
                            {
                                "package_name": "com.yurani.fuelmeter",
                                "title": "Fuelmeter - AI Fuel Tracker",
                                "version": "1.1.6",
                            }
                        ),
                        "",
                    )
                if cmd == "download":
                    out_dir = Path(argv[argv.index("-o") + 1])
                    (out_dir / "com.yurani.fuelmeter-45.apk").write_bytes(b"base")
                    return ProcessOutput(argv, 0, "Download complete!", "")
                return ProcessOutput(argv, 0, "", "")

            dm = DownloadManager(
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=ApkeepAdapter(binary="/usr/bin/apkeep", runner=fake_runner),
                runner=fake_runner,
                retry_sleep_seconds=0.0,
            )
            with mock.patch("grapk_lib.verifier.find_android_tool", return_value=None):
                res = dm.download_single("com.yurani.fuelmeter", output_root=tmp)

            self.assertEqual(res.version_name, "1.1.6")
            self.assertEqual(res.version_code, "45")
            self.assertEqual(res.output_dir.name, "1.1.6")

    def test_bulk_queue_continues_after_individual_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
                if argv[0].endswith("apkeep") and "--help" in argv:
                    return ProcessOutput(argv, 0, "[possible values: apk-pure, f-droid]", "")
                if argv[0].endswith("apkeep") and "-d" in argv:
                    out_dir = Path(argv[-1])
                    (out_dir / "org.mozilla.fennec_fdroid.apk").write_bytes(b"fdroid-apk")
                    return ProcessOutput(argv, 0, "ok", "")
                if argv[0].endswith("goopdl") and argv[1] == "info":
                    return ProcessOutput(argv, 4, "", "Not found")
                if argv[0].endswith("goopdl") and argv[1] == "download":
                    return ProcessOutput(argv, 4, "", "Not found")
                return ProcessOutput(argv, 0, "", "")

            dm = DownloadManager(
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=ApkeepAdapter(binary="/usr/bin/apkeep", runner=fake_runner),
                runner=fake_runner,
                retry_sleep_seconds=0.0,
            )
            with mock.patch("grapk_lib.verifier.find_android_tool", return_value=None):
                summary = dm.download_bulk(
                    ["com.missing.playapp", "https://f-droid.org/packages/org.mozilla.fennec_fdroid/"],
                    output_root=tmp,
                    concurrency=2,
                )

            self.assertEqual(summary["total"], 2)
            self.assertEqual(summary["failed_count"], 1)
            self.assertEqual(summary["succeeded_count"], 1)
            self.assertEqual(summary["items"][0]["status"], "failed")
            self.assertEqual(summary["items"][1]["status"], "succeeded")

    def test_cross_platform_path_safety_windows_and_posix(self) -> None:
        self.assertEqual(safe_subdir_name("1.19.0:beta*"), "1.19.0_beta")
        self.assertEqual(safe_subdir_name(".."), "unknown")
        win = PureWindowsPath("C:\\Users\\Alice\\Downloads\\Grapk") / "google-play" / "com.example.app"
        self.assertEqual(win.name, "com.example.app")


if __name__ == "__main__":
    unittest.main()
