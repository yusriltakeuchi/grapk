"""Unit tests for grapk-manifest.json generation and secret scrubbing."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import _load  # noqa: F401
from grapk_lib.manifest import write_grapk_manifest
from grapk_lib.models import ArtifactRecord, DownloadResult, VerificationSummary


class TestManifest(unittest.TestCase):
    def test_manifest_schema_multiple_files_and_no_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            res = DownloadResult(
                success=True,
                application_name="Spotify",
                package_id="com.spotify.music",
                source_id="google-play",
                source_name="Google Play",
                engine="goopdl",
                version_name="unknown",
                version_code="unknown",
                architecture="arm64",
                architecture_defaulted=True,
                packaging_mode="splits",
                output_dir=out_dir,
                manifest_path=None,
                artifacts=[
                    ArtifactRecord(
                        name="com.spotify.music-100.apk",
                        relative_path="com.spotify.music-100.apk",
                        path=out_dir / "com.spotify.music-100.apk",
                        artifact_type="base_apk",
                        size_bytes=1024,
                        sha256="a" * 64,
                        source_verified=True,
                        repackaged=False,
                        verification_note="Verified",
                    ),
                    ArtifactRecord(
                        name="com.spotify.music-100-config.arm64_v8a.apk",
                        relative_path="com.spotify.music-100-config.arm64_v8a.apk",
                        path=out_dir / "com.spotify.music-100-config.arm64_v8a.apk",
                        artifact_type="split_apk",
                        size_bytes=2048,
                        sha256="b" * 64,
                        source_verified=True,
                        repackaged=False,
                        verification_note="Verified",
                    ),
                ],
                verification=VerificationSummary(
                    download_complete=True,
                    files_exist=True,
                    files_non_empty=True,
                    local_sha256_computed=True,
                    source_digest_verified=True,
                    package_metadata_inspected=False,
                    signature_inspected=False,
                ),
                install_command="adb install-multiple a.apk b.apk",
                warnings=["Token ya29.a0FakeTokenShouldBeRedacted occurred in debug note"],
            )

            manifest_path = write_grapk_manifest(res)
            data = json.loads(manifest_path.read_text(encoding="utf-8"))

            self.assertEqual(data["schema_version"], 1)
            self.assertEqual(data["tool"], "Grapk")
            self.assertEqual(data["source"], {"id": "google-play", "name": "Google Play", "engine": "goopdl"})
            self.assertEqual(data["application"]["version_name"], "unknown")
            self.assertEqual(len(data["download"]["files"]), 2)
            self.assertEqual(data["download"]["files"][0]["size_bytes"], 1024)
            self.assertTrue(data["verification"]["source_digest_verified"])
            self.assertNotIn("ya29.a0FakeTokenShouldBeRedacted", json.dumps(data))


if __name__ == "__main__":
    unittest.main()
