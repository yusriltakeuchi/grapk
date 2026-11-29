"""Unit tests for artifact integrity verification and optional APK inspection."""

from __future__ import annotations

import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _load  # noqa: F401
from grapk_lib.models import GrapkIntegrityError, ProcessOutput
from grapk_lib.verifier import verify_downloaded_artifacts


class TestVerifier(unittest.TestCase):
    def test_google_play_integrity_manifest_and_unverified_obb(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            base_apk = out_dir / "com.example.game-10.apk"
            split_apk = out_dir / "com.example.game-10-config.arm64_v8a.apk"
            obb_file = out_dir / "main.10.com.example.game.obb"

            base_bytes = b"fake-base-apk-bytes"
            split_bytes = b"fake-split-apk-bytes"
            base_apk.write_bytes(base_bytes)
            split_apk.write_bytes(split_bytes)
            obb_file.write_bytes(b"fake-obb-data")

            def b64url_sha256(data: bytes) -> str:
                return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode("ascii").rstrip("=")

            integrity_path = out_dir / "integrity.json"
            integrity_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "files": [
                            {
                                "path": base_apk.name,
                                "size": len(base_bytes),
                                "algorithm": "sha256",
                                "digest": b64url_sha256(base_bytes),
                                "google_sha256": b64url_sha256(base_bytes),
                            },
                            {
                                "path": split_apk.name,
                                "size": len(split_bytes),
                                "algorithm": "sha256",
                                "digest": b64url_sha256(split_bytes),
                                "google_sha256": b64url_sha256(split_bytes),
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            with mock.patch("grapk_lib.verifier.find_android_tool", return_value=None):
                artifacts, summary = verify_downloaded_artifacts(
                    out_dir,
                    source_id="google-play",
                    integrity_manifest_path=integrity_path,
                    inspect_apk=True,
                )

            self.assertTrue(summary.download_complete)
            self.assertTrue(summary.source_digest_verified)
            self.assertFalse(summary.package_metadata_inspected)
            self.assertFalse(summary.signature_inspected)
            by_name = {a.name: a for a in artifacts}
            self.assertTrue(by_name[base_apk.name].source_verified)
            self.assertTrue(by_name[split_apk.name].source_verified)
            self.assertFalse(by_name[obb_file.name].source_verified)

    def test_digest_mismatch_raises_integrity_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            apk = out_dir / "com.example.app-1.apk"
            apk.write_bytes(b"tampered-content")
            integrity_path = out_dir / "integrity.json"
            integrity_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "files": [
                            {
                                "path": apk.name,
                                "size": len(b"tampered-content"),
                                "algorithm": "sha256",
                                "digest": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(GrapkIntegrityError):
                verify_downloaded_artifacts(
                    out_dir,
                    source_id="google-play",
                    integrity_manifest_path=integrity_path,
                    inspect_apk=False,
                )

    def test_empty_file_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            (out_dir / "empty.apk").write_bytes(b"")
            with self.assertRaises(GrapkIntegrityError):
                verify_downloaded_artifacts(out_dir, source_id="apk-pure", inspect_apk=False)

    def test_optional_aapt2_and_apksigner_inspection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            apk = out_dir / "app.apk"
            apk.write_bytes(b"apk-content")

            def fake_tool(name: str) -> str | None:
                if name == "aapt2":
                    return "/sdk/aapt2"
                if name == "apksigner":
                    return "/sdk/apksigner"
                return None

            def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
                if "aapt2" in argv[0]:
                    return ProcessOutput(
                        argv,
                        0,
                        "package: name='com.example.app' versionCode='42' versionName='2.1.0'\nsdkVersion:'24'\ntargetSdkVersion:'34'\nnative-code: 'arm64-v8a'\n",
                        "",
                    )
                return ProcessOutput(
                    argv,
                    0,
                    "Signer #1 certificate DN: CN=Example\nSigner #1 certificate SHA-256 digest: abcd1234\n",
                    "",
                )

            with mock.patch("grapk_lib.verifier.find_android_tool", side_effect=fake_tool):
                _, summary = verify_downloaded_artifacts(
                    out_dir,
                    source_id="apk-pure",
                    inspect_apk=True,
                    runner=fake_runner,
                )
            self.assertTrue(summary.package_metadata_inspected)
            self.assertTrue(summary.signature_inspected)
            self.assertFalse(summary.source_digest_verified)
            assert summary.apk_inspection is not None
            self.assertEqual(summary.apk_inspection["metadata"]["version_code"], "42")
            self.assertEqual(summary.apk_inspection["signature"]["cert_sha256"], "abcd1234")


if __name__ == "__main__":
    unittest.main()
