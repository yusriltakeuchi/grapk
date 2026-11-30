"""Unit tests for the PyFiglet welcome banner and wheel auto-installer."""

from __future__ import annotations

import hashlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import _load  # noqa: F401
from grapk_lib import __author__, __repo_url__, __version__, banner, installer
from grapk_lib.models import GrapkIntegrityError, GrapkSecurityError, GrapkValidationError


def _make_fake_pyfiglet_wheel(dest: Path, *, malicious_entry: bool = False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        if malicious_entry:
            zf.writestr("../../evil.txt", "boom")
        zf.writestr(
            "pyfiglet/__init__.py",
            '__version__ = "1.0.4"\n'
            'def figlet_format(text, font="slant"):\n'
            '    if font == "nonexistent_font":\n'
            '        class FontNotFound(Exception):\n'
            '            pass\n'
            '        raise FontNotFound(font)\n'
            '    return f"FIGLET[{font}]:{text}\\n"\n',
        )
    data = buf.getvalue()
    dest.write_bytes(data)
    return data


class TestBanner(unittest.TestCase):
    def test_ensure_pyfiglet_wheel_verifies_sha256_and_caches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"
            tmp_whl = Path(tmp) / "sample.whl"
            payload = _make_fake_pyfiglet_wheel(tmp_whl)
            expected_sha = hashlib.sha256(payload).hexdigest()

            saved_modules = {k: v for k, v in sys.modules.items() if k == "pyfiglet" or k.startswith("pyfiglet.")}
            for k in list(saved_modules):
                sys.modules.pop(k, None)
            orig_path = list(sys.path)

            try:
                with mock.patch.object(installer, "PYFIGLET_WHEEL_SHA256", expected_sha):
                    with mock.patch.dict("sys.modules", {}):
                        # Force ImportError on initial import_module("pyfiglet") when not cached yet
                        real_import = installer.importlib.import_module
                        first_call = {"done": False}

                        def fake_import(name: str):
                            if name == "pyfiglet" and not first_call["done"]:
                                first_call["done"] = True
                                raise ImportError("not installed")
                            return real_import(name)

                        with mock.patch.object(installer.importlib, "import_module", side_effect=fake_import):
                            mod = installer.ensure_pyfiglet_module(
                                auto_install=True,
                                tools_root=root,
                                downloader=lambda u, d: d.write_bytes(payload) and d or d,
                            )
                self.assertEqual(mod.__version__, "1.0.4")
                self.assertIsNotNone(installer.find_managed_pyfiglet_dir(tools_root=root))
            finally:
                sys.path[:] = orig_path
                for k in list(sys.modules):
                    if k == "pyfiglet" or k.startswith("pyfiglet."):
                        sys.modules.pop(k, None)
                sys.modules.update(saved_modules)

    def test_ensure_pyfiglet_rejects_sha256_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tools"
            with mock.patch.object(installer.importlib, "import_module", side_effect=ImportError("missing")):
                with self.assertRaises(GrapkIntegrityError):
                    installer.ensure_pyfiglet_module(
                        auto_install=True,
                        tools_root=root,
                        downloader=lambda u, d: d.write_bytes(b"corrupted-wheel") and d or d,
                    )

    def test_safe_extract_wheel_blocks_zip_slip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            whl = Path(tmp) / "bad.whl"
            _make_fake_pyfiglet_wheel(whl, malicious_entry=True)
            with self.assertRaises(GrapkSecurityError):
                installer._safe_extract_wheel(whl, Path(tmp) / "dest")

    def test_render_banner_includes_version_author_and_repo_url(self) -> None:
        fake_pyf = mock.MagicMock()
        fake_pyf.__version__ = "1.0.4"
        fake_pyf.figlet_format.return_value = "FIGLET_GRAPK\n"
        with mock.patch("grapk_lib.banner.ensure_pyfiglet_module", return_value=fake_pyf):
            res = banner.render_banner(font="slant")
        self.assertEqual(res["version"], __version__)
        self.assertEqual(res["author"], __author__)
        self.assertEqual(res["repo_url"], __repo_url__)
        self.assertEqual(res["rendered_with"], "pyfiglet")
        self.assertIn("FIGLET_GRAPK", res["banner"])
        self.assertIn(f"Grapk v{__version__}", res["banner"])
        self.assertIn("@yusriltakeuchi", res["banner"])
        self.assertIn("https://github.com/yusriltakeuchi/grapk", res["banner"])

    def test_render_banner_fallback_when_auto_install_disabled(self) -> None:
        with mock.patch(
            "grapk_lib.banner.ensure_pyfiglet_module",
            side_effect=installer.GrapkDependencyError("missing"),
        ):
            res = banner.render_banner(auto_install=False, allow_fallback=True)
        self.assertEqual(res["rendered_with"], "fallback")
        self.assertIn("@yusriltakeuchi", res["banner"])
        self.assertIn("https://github.com/yusriltakeuchi/grapk", res["banner"])

    def test_render_banner_rejects_invalid_font_name(self) -> None:
        with self.assertRaises(GrapkValidationError):
            banner.render_banner(font="bad font; rm -rf")


if __name__ == "__main__":
    unittest.main()
