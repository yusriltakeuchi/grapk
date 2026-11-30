"""Unit tests for the native IpatoolAdapter Apple App Store engine."""

from __future__ import annotations

import json
import plistlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any, List
from unittest import mock

import _load  # noqa: F401
from grapk_lib.cli import main as cli_main
from grapk_lib.download_manager import DownloadManager
from grapk_lib.engines.ipatool import IpatoolAdapter
from grapk_lib.models import (
    ENGINE_IPATOOL,
    GrapkAuthError,
    GrapkNotFoundError,
    ProcessOutput,
    SOURCE_APP_STORE,
)
from grapk_lib.process import redact_secrets


def _create_fake_ipa(dest: Path, *, bundle_id: str = "com.yurani.fuelmeter", version: str = "1.1.6") -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    plist_bytes = plistlib.dumps(
        {
            "CFBundleIdentifier": bundle_id,
            "CFBundleDisplayName": "Fuelmeter",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": "42",
            "MinimumOSVersion": "15.0",
            "DTPlatformName": "iphoneos",
        }
    )
    with zipfile.ZipFile(dest, "w") as zf:
        zf.writestr("Payload/Fuelmeter.app/Info.plist", plist_bytes)
        zf.writestr("Payload/Fuelmeter.app/SC_Info/Fuelmeter.sinf", b"FAKE_SINF_BYTES")
        zf.writestr("iTunesMetadata.plist", plistlib.dumps({"itemId": 6747055781}))
    return dest


class TestIpatoolAdapter(unittest.TestCase):
    def test_auth_status_scrubs_password_and_token(self) -> None:
        raw_account = json.dumps(
            {
                "name": "Yusril",
                "email": "user@example.com",
                "password_token": "SECRET_APPLE_TOKEN_VALUE",
                "password": "SUPER_SECRET_PASSWORD",
                "directory_services_id": "20020898417",
                "store_front": "143476-2,34",
                "pod": "56",
            }
        )

        def fake_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            return ProcessOutput(argv, 0, raw_account, "")

        adapter = IpatoolAdapter(binary="/opt/homebrew/bin/ipatool", runner=fake_runner)
        status = adapter.auth_status()
        self.assertTrue(status["logged_in"])
        self.assertEqual(status["email"], "user@example.com")
        self.assertNotIn("password", status)
        self.assertNotIn("password_token", status)
        serialized = json.dumps(status)
        self.assertNotIn("SECRET_APPLE_TOKEN_VALUE", serialized)
        self.assertNotIn("SUPER_SECRET_PASSWORD", serialized)

        # Verify redact_secrets also masks password_token in raw text
        redacted = redact_secrets(raw_account)
        self.assertNotIn("SECRET_APPLE_TOKEN_VALUE", redacted)
        self.assertNotIn("SUPER_SECRET_PASSWORD", redacted)

    def test_auth_login_requires_2fa_raises_actionable_error(self) -> None:
        def fake_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            return ProcessOutput(
                argv,
                1,
                "",
                "Error: login rejected; check your password, or rerun with --auth-code <code> if Apple is asking for two-factor authentication",
            )

        adapter = IpatoolAdapter(binary="/opt/homebrew/bin/ipatool", runner=fake_runner)
        with self.assertRaises(GrapkAuthError) as ctx:
            adapter.auth_login(email="user@example.com", password="pw", interactive=False)
        self.assertTrue(ctx.exception.details.get("requires_2fa"))

    def test_search_and_versions_normalization(self) -> None:
        def fake_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            if "search" in argv:
                return ProcessOutput(
                    argv,
                    0,
                    json.dumps(
                        [
                            {
                                "trackId": 6747055781,
                                "bundleId": "com.yurani.fuelmeter",
                                "trackName": "Fuelmeter",
                                "version": "1.1.6",
                                "price": 0.0,
                                "artistName": "Yusril",
                            }
                        ]
                    ),
                    "",
                )
            if "version" in argv and "list" in argv:
                return ProcessOutput(
                    argv,
                    0,
                    json.dumps(
                        {
                            "app_id": 6747055781,
                            "latest_external_version_id": "896364765",
                            "versions": [
                                {"external_version_id": "890000001", "version_string": "1.1.5"},
                                {"external_version_id": "896364765", "version_string": "1.1.6"},
                            ],
                        }
                    ),
                    "",
                )
            return ProcessOutput(argv, 0, "{}", "")

        adapter = IpatoolAdapter(binary="/opt/homebrew/bin/ipatool", runner=fake_runner)
        sr = adapter.search("Fuelmeter", limit=5, country="US")
        self.assertEqual(sr["results"][0]["package_id"], "com.yurani.fuelmeter")
        self.assertEqual(sr["results"][0]["app_id"], "6747055781")

        vers = adapter.list_versions("com.yurani.fuelmeter")
        self.assertEqual(len(vers), 2)
        self.assertEqual(vers[0]["version_code"], "896364765")
        self.assertTrue(vers[0]["latest"])

    def test_download_passes_explicit_ipa_file_and_inspects_plist(self) -> None:
        seen_cmds: List[List[str]] = []

        def fake_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            seen_cmds.append(list(argv))
            if "auth" in argv and "info" in argv:
                return ProcessOutput(
                    argv,
                    0,
                    json.dumps({"name": "Yusril", "email": "user@example.com", "password_token": "SECRET", "directory_services_id": "123", "store_front": "143476-2,34"}),
                    "",
                )
            if "download" in argv:
                out_idx = argv.index("-o") + 1
                out_path = Path(argv[out_idx])
                self.assertTrue(out_path.name.endswith(".ipa"), "ipatool -o must be an .ipa file path, not a directory")
                _create_fake_ipa(out_path)
                return ProcessOutput(
                    argv,
                    0,
                    "",
                    "Found: Fuelmeter (app id: 6747055781)\nDownloading latest version id: 896364765\nSaved to " + str(out_path),
                )
            if "--version" in argv:
                return ProcessOutput(argv, 0, "ipatool 0.1.8", "")
            return ProcessOutput(argv, 0, "{}", "")

        adapter = IpatoolAdapter(binary="/opt/homebrew/bin/ipatool", runner=fake_runner)
        manager = DownloadManager(ipatool=adapter, runner=fake_runner)

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(adapter, "_itunes_lookup", return_value={"trackName": "Fuelmeter", "bundleId": "com.yurani.fuelmeter", "trackId": 6747055781, "version": "1.1.6"}):
                result = manager.download_single(
                    "https://apps.apple.com/us/app/fuelmeter/id6747055781",
                    output_root=tmp,
                    packaging="bundle",  # should be bypassed cleanly for .ipa
                )

            self.assertTrue(result.success)
            self.assertEqual(result.source_id, SOURCE_APP_STORE)
            self.assertEqual(result.engine, ENGINE_IPATOOL)
            self.assertEqual(result.package_id, "com.yurani.fuelmeter")
            self.assertEqual(result.version_name, "1.1.6")
            self.assertEqual(result.version_code, "896364765")
            self.assertIsNone(result.install_command)
            self.assertTrue(result.verification.package_metadata_inspected)
            self.assertTrue(result.verification.signature_inspected)
            self.assertEqual(result.artifacts[0].artifact_type, "ipa")
            self.assertFalse(any("arm64" in w for w in result.warnings))

            dl_cmd = next(c for c in seen_cmds if "download" in c)
            self.assertIn("--purchase", dl_cmd)
            self.assertIn("-i", dl_cmd)
            manifest_txt = Path(result.manifest_path).read_text(encoding="utf-8")  # type: ignore[arg-type]
            self.assertNotIn("SECRET", manifest_txt)

    def test_download_requires_login_fails_honestly(self) -> None:
        def fake_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            return ProcessOutput(argv, 1, "", "Error: not logged in, run `ipatool auth login` first")

        adapter = IpatoolAdapter(binary="/opt/homebrew/bin/ipatool", runner=fake_runner)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(GrapkAuthError):
                adapter.download("com.yurani.fuelmeter", output_dir=Path(tmp))

    def test_cli_auth_status_json(self) -> None:
        def fake_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            return ProcessOutput(
                argv,
                0,
                json.dumps({"name": "Yusril", "email": "user@example.com", "password_token": "TOP_SECRET", "directory_services_id": "20020898417", "store_front": "143476-2,34"}),
                "",
            )

        fake_ipa = IpatoolAdapter(binary="/opt/homebrew/bin/ipatool", runner=fake_runner)
        rc = cli_main(["auth", "status", "--source", "app-store", "--json"], ipatool=fake_ipa)
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
