"""Unit tests for pymobiledevice3 iOS device discovery, pairing, and IPA installation."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, List
from unittest import mock

import _load  # noqa: F401
from grapk_lib.cli import main as cli_main
from grapk_lib.engines.ios_device import IosDeviceAdapter
from grapk_lib.engines.ipatool import IpatoolAdapter
from grapk_lib.models import (
    GrapkAuthError,
    GrapkNotFoundError,
    GrapkValidationError,
    ProcessOutput,
)
from test_ipatool_adapter import _create_fake_ipa


class TestIosDeviceAdapter(unittest.TestCase):
    def test_list_devices_parses_usbmux_json(self) -> None:
        sample = json.dumps(
            [
                {
                    "UniqueDeviceID": "00008130-00112233445566",
                    "DeviceName": "Yusril iPhone",
                    "ProductType": "iPhone16,2",
                    "ProductVersion": "18.1",
                    "ConnectionType": "USB",
                }
            ]
        )

        def fake_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            self.assertEqual(kw.get("env", {}).get("NO_COLOR"), "1")
            return ProcessOutput(argv, 0, sample, "")

        adapter = IosDeviceAdapter(binary="/tmp/pm3", runner=fake_runner)
        devs = adapter.list_devices(usb_only=True)
        self.assertEqual(len(devs), 1)
        self.assertEqual(devs[0]["udid"], "00008130-00112233445566")
        self.assertEqual(devs[0]["name"], "Yusril iPhone")
        self.assertEqual(devs[0]["ios_version"], "18.1")

    def test_install_ipa_triggers_pairing_when_unpaired(self) -> None:
        calls: List[List[str]] = []
        state = {"paired": False}

        def fake_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            calls.append(list(argv))
            if "usbmux" in argv:
                return ProcessOutput(
                    argv,
                    0,
                    json.dumps([{"UniqueDeviceID": "UDID-1", "DeviceName": "Test iPhone", "ProductType": "iPhone15,2", "ProductVersion": "18.0", "ConnectionType": "USB"}]),
                    "",
                )
            if "lockdown" in argv and "info" in argv:
                if not state["paired"]:
                    return ProcessOutput(argv, 1, "", "InvalidHostID: Device is not paired; Trust This Computer")
                return ProcessOutput(
                    argv,
                    0,
                    json.dumps({"UniqueDeviceID": "UDID-1", "DeviceName": "Test iPhone", "ProductType": "iPhone15,2", "ProductVersion": "18.0"}),
                    "",
                )
            if "lockdown" in argv and "pair" in argv:
                state["paired"] = True
                return ProcessOutput(argv, 0, "Successfully paired", "")
            if "apps" in argv and "install" in argv:
                return ProcessOutput(argv, 0, "Install complete", "")
            return ProcessOutput(argv, 0, "", "")

        adapter = IosDeviceAdapter(binary="/tmp/pm3", runner=fake_runner)
        with tempfile.TemporaryDirectory() as tmp:
            ipa = _create_fake_ipa(Path(tmp) / "Fuelmeter.ipa")
            res = adapter.install_ipa(ipa, auto_pair=True)

        self.assertTrue(res["installed"])
        self.assertTrue(res["paired_during_install"])
        self.assertEqual(res["device_udid"], "UDID-1")
        self.assertTrue(any("pair" in c for c in calls))
        self.assertTrue(any("install" in c for c in calls))

    def test_install_ipa_requires_udid_when_multiple_devices_connected(self) -> None:
        def fake_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            return ProcessOutput(
                argv,
                0,
                json.dumps([
                    {"UniqueDeviceID": "UDID-1", "DeviceName": "iPhone A"},
                    {"UniqueDeviceID": "UDID-2", "DeviceName": "iPhone B"},
                ]),
                "",
            )

        adapter = IosDeviceAdapter(binary="/tmp/pm3", runner=fake_runner)
        with tempfile.TemporaryDirectory() as tmp:
            ipa = _create_fake_ipa(Path(tmp) / "Fuelmeter.ipa")
            with self.assertRaises(GrapkValidationError):
                adapter.install_ipa(ipa)

    def test_pair_error_raises_auth_error_with_trust_hint(self) -> None:
        def fake_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            return ProcessOutput(argv, 1, "", "UserDeniedPairingError: user rejected Trust prompt")

        adapter = IosDeviceAdapter(binary="/tmp/pm3", runner=fake_runner)
        with self.assertRaises(GrapkAuthError) as ctx:
            adapter.pair_device(udid="UDID-1")
        self.assertTrue(ctx.exception.details.get("requires_pairing"))

    def test_cli_ios_devices_and_download_tty_prompt_skip_or_install(self) -> None:
        installed_calls: List[str] = []

        def fake_pm3_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            if "usbmux" in argv:
                return ProcessOutput(
                    argv,
                    0,
                    json.dumps([{"UniqueDeviceID": "UDID-1", "DeviceName": "My iPhone", "ProductType": "iPhone16,1", "ProductVersion": "18.1", "ConnectionType": "USB"}]),
                    "",
                )
            if "lockdown" in argv and "info" in argv:
                return ProcessOutput(argv, 0, json.dumps({"UniqueDeviceID": "UDID-1", "DeviceName": "My iPhone", "ProductVersion": "18.1"}), "")
            if "apps" in argv and "install" in argv:
                installed_calls.append(argv[-1])
                return ProcessOutput(argv, 0, "Installed", "")
            return ProcessOutput(argv, 0, "", "")

        def fake_ipa_runner(argv: List[str], **kw: Any) -> ProcessOutput:
            if "auth" in argv and "info" in argv:
                return ProcessOutput(argv, 0, json.dumps({"email": "u@example.com", "directory_services_id": "1", "store_front": "143476-2,34"}), "")
            if "download" in argv:
                out_path = Path(argv[argv.index("-o") + 1])
                _create_fake_ipa(out_path)
                return ProcessOutput(argv, 0, "", "Found: Fuelmeter (app id: 6747055781)\nDownloading latest version id: 896364765")
            if "version" in argv and "list" in argv:
                return ProcessOutput(argv, 0, json.dumps({"versions": [{"external_version_id": "896364765"}], "latest_external_version_id": "896364765"}), "")
            return ProcessOutput(argv, 0, "ipatool 0.1.8", "")

        ios_dev = IosDeviceAdapter(binary="/tmp/pm3", runner=fake_pm3_runner)
        ipa_eng = IpatoolAdapter(binary="/tmp/ipatool", runner=fake_ipa_runner)

        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc = cli_main(["ios", "devices", "--json"], ios_device=ios_dev)
        self.assertEqual(rc, 0)
        self.assertIn("My iPhone", buf.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(ipa_eng, "_itunes_lookup", return_value={"trackName": "Fuelmeter", "bundleId": "com.yurani.fuelmeter", "trackId": 6747055781, "version": "1.1.6"}):
                with mock.patch("sys.stdin.isatty", return_value=True):
                    # Case 1: user answers "n" -> no install
                    with mock.patch("builtins.input", return_value="n"), mock.patch("sys.stdout", io.StringIO()):
                        rc_no = cli_main(
                            ["download", "com.yurani.fuelmeter", "--source", "app-store", "-o", tmp, "--no-banner"],
                            ipatool=ipa_eng,
                            ios_device=ios_dev,
                        )
                    self.assertEqual(rc_no, 0)
                    self.assertEqual(len(installed_calls), 0)

                    # Case 2: user answers "y" -> installs via pymobiledevice3
                    with mock.patch("builtins.input", return_value="y"), mock.patch("sys.stdout", io.StringIO()):
                        rc_yes = cli_main(
                            ["download", "com.yurani.fuelmeter", "--source", "app-store", "-o", tmp, "--no-banner"],
                            ipatool=ipa_eng,
                            ios_device=ios_dev,
                        )
                    self.assertEqual(rc_yes, 0)
                    self.assertEqual(len(installed_calls), 1)


if __name__ == "__main__":
    unittest.main()
