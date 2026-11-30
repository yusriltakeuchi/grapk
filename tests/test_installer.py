"""Unit tests for the cross-platform version-locked tool installer."""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _load  # noqa: F401
from grapk_lib import installer
from grapk_lib.models import (
    GrapkDependencyError,
    GrapkIntegrityError,
    GrapkSecurityError,
    GrapkValidationError,
    ProcessOutput,
)
from grapk_lib.process import SKILL_DIR


class TestInstaller(unittest.TestCase):
    def test_detect_host_platform_normalization(self) -> None:
        self.assertEqual(installer.detect_host_platform(system="Darwin", machine="arm64"), ("darwin", "arm64"))
        self.assertEqual(installer.detect_host_platform(system="Darwin", machine="x86_64"), ("darwin", "x86_64"))
        self.assertEqual(installer.detect_host_platform(system="Linux", machine="aarch64"), ("linux", "arm64"))
        self.assertEqual(installer.detect_host_platform(system="Linux", machine="x86_64"), ("linux", "x86_64"))
        self.assertEqual(installer.detect_host_platform(system="Linux", machine="armv7l"), ("linux", "armv7l"))
        self.assertEqual(installer.detect_host_platform(system="Windows", machine="AMD64"), ("windows", "x86_64"))
        self.assertEqual(installer.detect_host_platform(system="Windows", machine="ARM64"), ("windows", "arm64"))
        with self.assertRaises(GrapkValidationError):
            installer.detect_host_platform(system="Solaris", machine="sparc")

    def test_resolve_locked_artifact_matrix(self) -> None:
        mac_goopdl = installer.resolve_locked_artifact("goopdl", system="Darwin", machine="arm64")
        self.assertIsNotNone(mac_goopdl)
        self.assertEqual(mac_goopdl.version, "2.0.4")
        self.assertEqual(mac_goopdl.asset_name, "goopdl-macos-arm64")

        win_apkeep = installer.resolve_locked_artifact("apkeep", system="Windows", machine="AMD64")
        self.assertIsNotNone(win_apkeep)
        self.assertEqual(win_apkeep.version, "1.0.0")
        self.assertEqual(win_apkeep.asset_name, "apkeep-x86_64-pc-windows-msvc.exe")

        mac_apkeep = installer.resolve_locked_artifact("apkeep", system="Darwin", machine="arm64")
        self.assertIsNone(mac_apkeep)

        apkeditor = installer.resolve_locked_artifact("apkeditor", system="Linux", machine="x86_64")
        self.assertIsNotNone(apkeditor)
        self.assertEqual(apkeditor.version, "1.4.9")
        self.assertEqual(apkeditor.asset_name, "APKEditor-1.4.9.jar")

        mac_ipatool = installer.resolve_locked_artifact("ipatool", system="Darwin", machine="arm64")
        self.assertIsNotNone(mac_ipatool)
        self.assertEqual(mac_ipatool.version, "0.1.8")
        self.assertEqual(mac_ipatool.asset_name, "ipatool-rs-aarch64-apple-darwin.tar.xz")

    def test_refuses_tools_dir_inside_skill_dir(self) -> None:
        with self.assertRaises(GrapkSecurityError):
            installer.get_tools_root(SKILL_DIR / "tools")

    def test_install_tool_verifies_sha256_and_caches(self) -> None:
        payload = b"fake-goopdl-binary-bytes"
        expected_sha = hashlib.sha256(payload).hexdigest()
        spec = installer.LockedArtifactSpec(
            tool="goopdl",
            version=installer.LOCKED_GOOPDL_VERSION,
            asset_name="goopdl-macos-arm64",
            url="https://github.com/Villoh/goopdl/releases/download/v2.0.4/goopdl-macos-arm64",
            sha256=expected_sha,
            executable=True,
        )

        calls: list[list[str]] = []

        def fake_downloader(url: str, dest: Path) -> Path:
            dest.write_bytes(payload)
            return dest

        def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
            calls.append(list(argv))
            return ProcessOutput(argv, 0, f"goopdl {installer.LOCKED_GOOPDL_VERSION}", "")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"
            with mock.patch.object(installer, "resolve_locked_artifact", return_value=spec):
                res = installer.install_tool(
                    "goopdl",
                    tools_root=root,
                    downloader=fake_downloader,
                    runner=fake_runner,
                    system="Darwin",
                    machine="arm64",
                )
                self.assertFalse(res["already_installed"])
                self.assertTrue(res["version_locked"])
                installed_path = Path(res["path"])
                self.assertTrue(installed_path.is_file())
                if os.name != "nt":
                    self.assertTrue(os.access(installed_path, os.X_OK))

                # Second call uses cached locked artifact without re-downloading.
                res2 = installer.install_tool(
                    "goopdl",
                    tools_root=root,
                    downloader=lambda u, d: (_ for _ in ()).throw(AssertionError("should not download again")),
                    runner=fake_runner,
                    system="Darwin",
                    machine="arm64",
                )
                self.assertTrue(res2["already_installed"])
                self.assertEqual(res2["method"], "managed-cache")
                self.assertEqual(len(calls), 2)

    def test_install_tool_rejects_sha256_mismatch(self) -> None:
        def bad_downloader(url: str, dest: Path) -> Path:
            dest.write_bytes(b"tampered-bytes")
            return dest

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"
            with self.assertRaises(GrapkIntegrityError):
                installer.install_tool(
                    "apkeditor",
                    tools_root=root,
                    downloader=bad_downloader,
                    system="Darwin",
                    machine="arm64",
                )
            expected_jar = root / "apkeditor" / installer.LOCKED_APKEDITOR_VERSION / f"APKEditor-{installer.LOCKED_APKEDITOR_VERSION}.jar"
            self.assertFalse(expected_jar.exists())

    def test_install_apkeditor_without_java_caches_jar_with_warning(self) -> None:
        payload = b"fake-jar-bytes"
        expected_sha = hashlib.sha256(payload).hexdigest()
        spec = installer.LockedArtifactSpec(
            tool="apkeditor",
            version=installer.LOCKED_APKEDITOR_VERSION,
            asset_name=f"APKEditor-{installer.LOCKED_APKEDITOR_VERSION}.jar",
            url="https://github.com/REAndroid/APKEditor/releases/download/V1.4.9/APKEditor-1.4.9.jar",
            sha256=expected_sha,
            executable=False,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"
            with mock.patch.object(installer, "resolve_locked_artifact", return_value=spec):
                with mock.patch("grapk_lib.installer.shutil.which", return_value=None):
                    res = installer.install_tool(
                        "apkeditor",
                        tools_root=root,
                        downloader=lambda u, d: d.write_bytes(payload) and d or d,
                        system="Linux",
                        machine="x86_64",
                    )
            self.assertTrue(Path(res["path"]).is_file())
            self.assertTrue(any("java" in w.lower() for w in res["warnings"]))

    def test_install_apkeditor_accepts_version_exit_code_2(self) -> None:
        payload = b"fake-jar-bytes"
        expected_sha = hashlib.sha256(payload).hexdigest()
        spec = installer.LockedArtifactSpec(
            tool="apkeditor",
            version=installer.LOCKED_APKEDITOR_VERSION,
            asset_name=f"APKEditor-{installer.LOCKED_APKEDITOR_VERSION}.jar",
            url="https://github.com/REAndroid/APKEditor/releases/download/V1.4.9/APKEditor-1.4.9.jar",
            sha256=expected_sha,
            executable=False,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"
            with mock.patch.object(installer, "resolve_locked_artifact", return_value=spec):
                with mock.patch("grapk_lib.installer.shutil.which", return_value="/usr/bin/java"):
                    res = installer.install_tool(
                        "apkeditor",
                        tools_root=root,
                        downloader=lambda u, d: d.write_bytes(payload) and d or d,
                        runner=lambda argv, **kw: ProcessOutput(
                            argv, 2, "APKEditor version 1.4.9, ARSCLib version 1.3.9", ""
                        ),
                        system="Linux",
                        machine="x86_64",
                    )
            self.assertEqual(res["detected_version"], "APKEditor version 1.4.9, ARSCLib version 1.3.9")
            self.assertEqual(res["warnings"], [])

    def test_macos_apkeep_uses_cargo_locked_when_available(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"

            def fake_which(name: str) -> str | None:
                return "/opt/homebrew/bin/cargo" if name == "cargo" else None

            def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
                if "install" in argv:
                    root_idx = argv.index("--root") + 1
                    exe = Path(argv[root_idx]) / "bin" / "apkeep"
                    exe.parent.mkdir(parents=True, exist_ok=True)
                    exe.write_bytes(b"#!/bin/sh\necho apkeep 1.0.0\n")
                    exe.chmod(0o755)
                    return ProcessOutput(argv, 0, "Installed apkeep v1.0.0", "")
                return ProcessOutput(argv, 0, "apkeep 1.0.0", "")

            with mock.patch("grapk_lib.installer.shutil.which", side_effect=fake_which):
                res = installer.install_tool(
                    "apkeep",
                    tools_root=root,
                    runner=fake_runner,
                    system="Darwin",
                    machine="arm64",
                )
            self.assertEqual(res["method"], "cargo-locked")
            self.assertTrue(res["version_locked"])
            self.assertTrue(Path(res["path"]).is_file())

    def test_macos_apkeep_without_cargo_requires_explicit_brew_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"
            with mock.patch("grapk_lib.installer.shutil.which", side_effect=lambda n: "/opt/homebrew/bin/brew" if n == "brew" else None):
                with self.assertRaises(GrapkDependencyError):
                    installer.install_tool(
                        "apkeep",
                        tools_root=root,
                        system="Darwin",
                        machine="arm64",
                        allow_brew_fallback=False,
                    )

    def test_macos_apkeep_brew_fallback_warns_about_version_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"
            installed_flag = {"done": False}

            def fake_which(name: str) -> str | None:
                if name == "brew":
                    return "/opt/homebrew/bin/brew"
                if name == "apkeep" and installed_flag["done"]:
                    return "/opt/homebrew/bin/apkeep"
                return None

            def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
                if argv[0].endswith("brew"):
                    installed_flag["done"] = True
                    return ProcessOutput(argv, 0, "Installed apkeep 1.1.0", "")
                return ProcessOutput(argv, 0, "apkeep 1.1.0", "")

            with mock.patch("grapk_lib.installer.shutil.which", side_effect=fake_which):
                res = installer.install_tool(
                    "apkeep",
                    tools_root=root,
                    runner=fake_runner,
                    system="Darwin",
                    machine="arm64",
                    allow_brew_fallback=True,
                )
            self.assertEqual(res["method"], "homebrew-fallback")
            self.assertFalse(res["version_locked"])
            self.assertTrue(any("Huawei AppGallery" in w for w in res["warnings"]))

    def test_install_ipatool_extracts_tar_xz_with_sha256_check(self) -> None:
        import io
        import tarfile

        bin_bytes = b"#!/bin/sh\necho ipatool 0.1.8\n"
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:xz") as tf:
            ti = tarfile.TarInfo("ipatool-rs/ipatool")
            ti.size = len(bin_bytes)
            ti.mode = 0o755
            tf.addfile(ti, io.BytesIO(bin_bytes))
        archive_bytes = buf.getvalue()
        expected_sha = hashlib.sha256(archive_bytes).hexdigest()

        spec = installer.LockedArtifactSpec(
            tool="ipatool",
            version=installer.LOCKED_IPATOOL_VERSION,
            asset_name="ipatool-rs-aarch64-apple-darwin.tar.xz",
            url="https://github.com/Kosthi/ipatool-rs/releases/download/v0.1.8/ipatool-rs-aarch64-apple-darwin.tar.xz",
            sha256=expected_sha,
            executable=True,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"
            with mock.patch.object(installer, "resolve_locked_artifact", return_value=spec):
                res = installer.install_tool(
                    "ipatool",
                    tools_root=root,
                    downloader=lambda u, d: d.write_bytes(archive_bytes) and d or d,
                    runner=lambda argv, **kw: ProcessOutput(argv, 0, "ipatool 0.1.8", ""),
                    system="Darwin",
                    machine="arm64",
                )
            installed = Path(res["path"])
            self.assertTrue(installed.is_file())
            self.assertEqual(installed.read_bytes(), bin_bytes)

    def test_install_pymobiledevice3_creates_isolated_venv(self) -> None:
        calls: list[list[str]] = []

        def fake_runner(argv: list[str], **kw: object) -> ProcessOutput:
            calls.append(list(argv))
            if "venv" in argv and "pip" not in argv:
                venv_path = Path(argv[-1])
                (venv_path / "bin").mkdir(parents=True, exist_ok=True)
                (venv_path / "bin" / "python").write_text("#!/bin/sh\n", encoding="utf-8")
                return ProcessOutput(argv, 0, "created venv", "")
            if "pip" in argv and "install" in argv:
                py_idx = argv.index("--python") + 1
                pm3 = Path(argv[py_idx]).parent / "pymobiledevice3"
                pm3.write_text("#!/bin/sh\necho 11.67.1\n", encoding="utf-8")
                pm3.chmod(0o755)
                return ProcessOutput(argv, 0, "Installed pymobiledevice3", "")
            return ProcessOutput(argv, 0, "11.67.1", "")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"
            with mock.patch("grapk_lib.installer.shutil.which", side_effect=lambda n: "/usr/local/bin/uv" if n == "uv" else None):
                res = installer.install_tool(
                    "pymobiledevice3",
                    tools_root=root,
                    runner=fake_runner,
                    system="Darwin",
                    machine="arm64",
                )
            self.assertEqual(res["method"], "uv-venv")
            self.assertEqual(res["version"], installer.LOCKED_PYMOBILEDEVICE3_VERSION)
            self.assertTrue(Path(res["path"]).is_file())


if __name__ == "__main__":
    unittest.main()
