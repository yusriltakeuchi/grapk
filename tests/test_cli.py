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
from grapk_lib import __version__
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

    def test_fdroid_search_human_and_json_preserve_source_dict(self) -> None:
        def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
            return ProcessOutput(argv, 0, "[possible values: apk-pure, f-droid]", "")

        fdroid_payload = {
            "apps": [
                {
                    "name": "Fennec F-Droid",
                    "summary": "Browse the web",
                    "url": "https://f-droid.org/en/packages/org.mozilla.fennec_fdroid",
                }
            ]
        }
        apkeep = ApkeepAdapter(
            binary="/opt/homebrew/bin/apkeep",
            runner=fake_runner,
            http_getter=lambda url, timeout=15: fdroid_payload,
        )
        buf_human = io.StringIO()
        with redirect_stdout(buf_human):
            rc = main(
                ["search", "Firefox", "--source", "f-droid"],
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=apkeep,
            )
        self.assertEqual(rc, 0)
        self.assertIn("Search Source: F-Droid (Engine: apkeep)", buf_human.getvalue())
        self.assertIn("org.mozilla.fennec_fdroid", buf_human.getvalue())

        buf_json = io.StringIO()
        with redirect_stdout(buf_json):
            rc_json = main(
                ["search", "Firefox", "--source", "f-droid", "--json"],
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=apkeep,
            )
        self.assertEqual(rc_json, 0)
        parsed = json.loads(buf_json.getvalue())
        self.assertEqual(parsed["source"], {"id": "f-droid", "name": "F-Droid"})

    def test_apkpure_search_human_reports_limitation_cleanly(self) -> None:
        def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
            return ProcessOutput(argv, 0, "[possible values: apk-pure, f-droid]", "")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(
                ["search", "VLC", "--source", "apk-pure"],
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=ApkeepAdapter(binary="/opt/homebrew/bin/apkeep", runner=fake_runner),
            )
        self.assertEqual(rc, 0)
        self.assertIn("Search Source: APKPure (Engine: apkeep)", buf.getvalue())
        self.assertIn("Limitation:", buf.getvalue())

    def test_install_subcommand_json(self) -> None:
        fake_report = {
            "host_os": "darwin",
            "host_arch": "arm64",
            "tools_directory": "/tmp/grapk-tools",
            "locked_versions": {"goopdl": "2.0.4", "apkeep": "1.0.0", "apkeditor": "1.4.9"},
            "total": 3,
            "succeeded_count": 3,
            "failed_count": 0,
            "items": [
                {
                    "tool": "goopdl",
                    "version": "2.0.4",
                    "detected_version": "goopdl 2.0.4",
                    "version_locked": True,
                    "method": "github-release-sha256",
                    "path": "/tmp/grapk-tools/goopdl/2.0.4/goopdl",
                    "status": "succeeded",
                    "already_installed": False,
                    "warnings": [],
                }
            ],
        }
        buf = io.StringIO()
        with mock.patch("grapk_lib.cli.install_tools", return_value=fake_report) as inst_mock:
            with redirect_stdout(buf):
                rc = main(["install", "--json"])
        self.assertEqual(rc, 0)
        inst_mock.assert_called_once()
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["command"], "install")
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["locked_versions"]["apkeep"], "1.0.0")

    def test_doctor_warns_on_version_mismatch(self) -> None:
        def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
            exe = argv[0]
            if "goopdl" in exe:
                if "--version" in argv:
                    return ProcessOutput(argv, 0, "goopdl 2.0.4", "")
                if "--help" in argv:
                    return ProcessOutput(argv, 0, "Usage: goopdl", "")
                if "auth" in argv:
                    return ProcessOutput(argv, 0, "Mode    : anonymous", "")
            if "apkeep" in exe:
                if "--version" in argv:
                    return ProcessOutput(argv, 0, "apkeep 1.1.0", "")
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
            apkeep_check = next(c for c in payload["checks"] if c["name"] == "apkeep version")
            self.assertEqual(apkeep_check["level"], "WARN")
            self.assertIn("locked 1.0.0", apkeep_check["action"])

    def test_banner_json_and_human_output(self) -> None:
        fake_pyf = mock.MagicMock()
        fake_pyf.__version__ = "1.0.4"
        fake_pyf.figlet_format.return_value = "FIGLET_GRAPK_ART\n"

        with mock.patch("grapk_lib.banner.ensure_pyfiglet_module", return_value=fake_pyf):
            buf_json = io.StringIO()
            with redirect_stdout(buf_json):
                rc_json = main(["banner", "--json"])
            self.assertEqual(rc_json, 0)
            payload = json.loads(buf_json.getvalue())
            self.assertEqual(payload["command"], "banner")
            self.assertEqual(payload["version"], __version__)
            self.assertEqual(payload["author"], "@yusriltakeuchi")
            self.assertEqual(payload["repo_url"], "https://github.com/yusriltakeuchi/grapk")
            self.assertIn("FIGLET_GRAPK_ART", payload["banner"])

            buf_human = io.StringIO()
            with redirect_stdout(buf_human):
                rc_human = main(["banner"])
            self.assertEqual(rc_human, 0)
            out = buf_human.getvalue()
            self.assertIn("FIGLET_GRAPK_ART", out)
            self.assertIn("@yusriltakeuchi", out)
            self.assertIn("https://github.com/yusriltakeuchi/grapk", out)

    def test_samsung_info_and_latest_via_grapk_adapter(self) -> None:
        from grapk_lib.engines.grapk import GrapkAdapter, SamsungGalaxyStoreProvider

        xml_ok = (
            '<?xml version="1.0" encoding="utf-8"?>'
            "<result>"
            "<appId>com.sec.android.app.sbrowser</appId>"
            "<resultCode>1</resultCode>"
            "<resultMsg>Download URI Available</resultMsg>"
            "<downloadURI><![CDATA[https://aka-dn.gw.samsungapps.com/test.apk]]></downloadURI>"
            "<contentSize>1024</contentSize>"
            "<versionCode>1310081502</versionCode>"
            "<versionName>31.0.0.81</versionName>"
            "<productId>000005046627</productId>"
            "<productName><![CDATA[Samsung Browser]]></productName>"
            "</result>"
        )
        def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
            return ProcessOutput(argv, 0, "[possible values: apk-pure, f-droid]", "")

        grapk_eng = GrapkAdapter(
            providers=[SamsungGalaxyStoreProvider(text_fetcher=lambda u, t=20: xml_ok)]
        )
        buf_info = io.StringIO()
        with redirect_stdout(buf_info):
            rc_info = main(
                ["info", "com.sec.android.app.sbrowser", "--source", "samsung", "--json"],
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=ApkeepAdapter(binary="/usr/bin/apkeep", runner=fake_runner),
                grapk_engine=grapk_eng,
            )
        self.assertEqual(rc_info, 0)
        p_info = json.loads(buf_info.getvalue())
        self.assertEqual(p_info["engine"], "grapk")
        self.assertEqual(p_info["source"]["id"], "samsung-galaxy-store")
        self.assertEqual(p_info["info"]["name"], "Samsung Browser")

        buf_latest = io.StringIO()
        with redirect_stdout(buf_latest):
            rc_latest = main(
                ["latest", "https://galaxystore.samsung.com/detail/com.sec.android.app.sbrowser", "--json"],
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=ApkeepAdapter(binary="/usr/bin/apkeep", runner=fake_runner),
                grapk_engine=grapk_eng,
            )
        self.assertEqual(rc_latest, 0)
        p_latest = json.loads(buf_latest.getvalue())
        self.assertEqual(p_latest["engine"], "grapk")
        self.assertEqual(p_latest["latest_version_code"], "1310081502")


if __name__ == "__main__":
    unittest.main()
