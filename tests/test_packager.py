"""Unit tests for selectable split-APK packaging (splits | bundle | merge)."""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import _load  # noqa: F401
from grapk_lib.models import (
    ArtifactRecord,
    GrapkDependencyError,
    GrapkSecurityError,
    ProcessOutput,
    VerificationSummary,
)
from grapk_lib.packager import apply_packaging_mode
from grapk_lib.verifier import compute_sha256


def _sample_artifacts(out_dir: Path) -> tuple[list[ArtifactRecord], VerificationSummary]:
    base = out_dir / "org.localsend.localsend_app-65.apk"
    arm = out_dir / "org.localsend.localsend_app-65-config.arm64_v8a.apk"
    base.write_bytes(b"base-apk")
    arm.write_bytes(b"arm64-split-apk")
    artifacts = [
        ArtifactRecord(
            name=base.name,
            relative_path=base.name,
            path=base,
            artifact_type="base_apk",
            size_bytes=base.stat().st_size,
            sha256=compute_sha256(base),
            source_verified=True,
            verification_note="Verified",
        ),
        ArtifactRecord(
            name=arm.name,
            relative_path=arm.name,
            path=arm,
            artifact_type="split_apk",
            size_bytes=arm.stat().st_size,
            sha256=compute_sha256(arm),
            source_verified=True,
            verification_note="Verified",
        ),
    ]
    summary = VerificationSummary(
        download_complete=True,
        files_exist=True,
        files_non_empty=True,
        local_sha256_computed=True,
        source_digest_verified=True,
        package_metadata_inspected=False,
        signature_inspected=False,
    )
    return artifacts, summary


class TestPackager(unittest.TestCase):
    def test_splits_mode_leaves_files_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            artifacts, summary = _sample_artifacts(out_dir)
            updated, _, warnings = apply_packaging_mode(
                packaging_mode="splits",
                package_id="org.localsend.localsend_app",
                version_label="65",
                output_dir=out_dir,
                artifacts=artifacts,
                verification=summary,
            )
            self.assertEqual(len(updated), 2)
            self.assertEqual(warnings, [])

    def test_bundle_mode_creates_unmodified_apks_zip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            artifacts, summary = _sample_artifacts(out_dir)
            updated, _, _ = apply_packaging_mode(
                packaging_mode="bundle",
                package_id="org.localsend.localsend_app",
                version_label="65",
                output_dir=out_dir,
                artifacts=artifacts,
                verification=summary,
            )
            bundle_items = [a for a in updated if a.artifact_type == "bundle_apks"]
            self.assertEqual(len(bundle_items), 1)
            bundle = bundle_items[0]
            self.assertTrue(bundle.source_verified)
            self.assertFalse(bundle.repackaged)
            with zipfile.ZipFile(bundle.path, "r") as zf:
                self.assertEqual(
                    sorted(zf.namelist()),
                    [
                        "org.localsend.localsend_app-65-config.arm64_v8a.apk",
                        "org.localsend.localsend_app-65.apk",
                    ],
                )
                self.assertEqual(zf.read("org.localsend.localsend_app-65.apk"), b"base-apk")

    def test_merge_mode_blocked_without_explicit_ack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            artifacts, summary = _sample_artifacts(out_dir)
            with self.assertRaises(GrapkSecurityError):
                apply_packaging_mode(
                    packaging_mode="merge",
                    package_id="org.localsend.localsend_app",
                    version_label="65",
                    output_dir=out_dir,
                    artifacts=artifacts,
                    verification=summary,
                    acknowledge_merge_resign=False,
                )

    def test_merge_mode_missing_apkeditor_raises_dependency_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            artifacts, summary = _sample_artifacts(out_dir)
            with mock.patch("grapk_lib.packager.shutil.which", return_value=None):
                with mock.patch("grapk_lib.packager.find_managed_tool", return_value=None):
                    with mock.patch.dict("os.environ", {}, clear=True):
                        with self.assertRaises(GrapkDependencyError):
                            apply_packaging_mode(
                                packaging_mode="merge",
                                package_id="org.localsend.localsend_app",
                                version_label="65",
                                output_dir=out_dir,
                                artifacts=artifacts,
                                verification=summary,
                                acknowledge_merge_resign=True,
                                auto_install=False,
                            )

    def test_merge_mode_auto_install_apkeditor_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            artifacts, summary = _sample_artifacts(out_dir)

            def fake_which(name: str) -> str | None:
                return "/usr/bin/java" if name == "java" else None

            def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
                if "m" in argv and "-o" in argv:
                    out_file = Path(argv[argv.index("-o") + 1])
                    out_file.write_bytes(b"merged-universal-apk")
                    return ProcessOutput(argv, 0, "Merged OK", "")
                return ProcessOutput(argv, 1, "", "unsigned")

            with mock.patch("grapk_lib.packager.shutil.which", side_effect=fake_which):
                with mock.patch("grapk_lib.packager.find_managed_tool", return_value=None):
                    with mock.patch(
                        "grapk_lib.packager.ensure_tool_installed",
                        return_value="/tmp/tools/apkeditor/1.4.9/APKEditor-1.4.9.jar",
                    ) as ens:
                        with mock.patch("grapk_lib.packager.find_android_tool", return_value=None):
                            with mock.patch.dict("os.environ", {}, clear=True):
                                updated, _, _ = apply_packaging_mode(
                                    packaging_mode="merge",
                                    package_id="org.localsend.localsend_app",
                                    version_label="65",
                                    output_dir=out_dir,
                                    artifacts=artifacts,
                                    verification=summary,
                                    acknowledge_merge_resign=True,
                                    auto_install=True,
                                    runner=fake_runner,
                                )
            ens.assert_called_once()
            self.assertTrue(any(a.artifact_type == "merged_apk" for a in updated))

    def test_merge_mode_with_mocked_apkeditor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            artifacts, summary = _sample_artifacts(out_dir)

            def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
                if "m" in argv and "-o" in argv:
                    out_file = Path(argv[argv.index("-o") + 1])
                    out_file.write_bytes(b"merged-universal-apk")
                    return ProcessOutput(argv, 0, "Merged OK", "")
                return ProcessOutput(argv, 1, "", "unsigned")

            with mock.patch("grapk_lib.packager._find_apkeditor_command", return_value=["/usr/local/bin/apkeditor"]):
                with mock.patch("grapk_lib.packager.find_android_tool", return_value=None):
                    updated, _, warnings = apply_packaging_mode(
                        packaging_mode="merge",
                        package_id="org.localsend.localsend_app",
                        version_label="65",
                        output_dir=out_dir,
                        artifacts=artifacts,
                        verification=summary,
                        acknowledge_merge_resign=True,
                        runner=fake_runner,
                    )

            merged = [a for a in updated if a.artifact_type == "merged_apk"]
            self.assertEqual(len(merged), 1)
            self.assertTrue(merged[0].repackaged)
            self.assertFalse(merged[0].source_verified)
            self.assertTrue(any("repackaged" in w.lower() for w in warnings))


if __name__ == "__main__":
    unittest.main()
