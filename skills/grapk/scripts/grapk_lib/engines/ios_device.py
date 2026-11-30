"""Adapter for pymobiledevice3 iOS/iPadOS device discovery, pairing, and IPA installation."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..installer import (
    LOCKED_PYMOBILEDEVICE3_VERSION,
    ensure_tool_installed,
    find_managed_tool,
    prefer_managed_tools,
)
from ..models import (
    GrapkAuthError,
    GrapkDependencyError,
    GrapkExecutionError,
    GrapkNotFoundError,
    GrapkTransientError,
    GrapkValidationError,
    ProcessOutput,
)
from ..process import SubprocessRunner, redact_secrets, run_subprocess

PYMOBILEDEVICE3_URL = "https://pypi.org/project/pymobiledevice3/"
_VERSION_RE = re.compile(r"([0-9]+(?:\.[0-9]+)+)")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _extract_json(text: str) -> Any:
    clean = _ANSI_RE.sub("", text or "").strip()
    if not clean:
        return None
    for idx, ch in enumerate(clean):
        if ch in "{[":
            try:
                parsed, _ = json.JSONDecoder().raw_decode(clean, idx)
                return parsed
            except json.JSONDecodeError:
                continue
    return None


class IosDeviceAdapter:
    """Wrapper around pymobiledevice3 for USB/Wi-Fi iOS device pairing and IPA installation."""

    def __init__(
        self,
        *,
        binary: Optional[str] = None,
        runner: SubprocessRunner = run_subprocess,
        auto_install: bool = False,
        prefer_managed: Optional[bool] = None,
    ) -> None:
        self._explicit_binary = binary
        self._runner = runner
        self._auto_install = auto_install
        self._prefer_managed = prefer_managed

    def detect_binary(self) -> Optional[str]:
        """Locate pymobiledevice3 via override, PATH, or managed isolated venv."""
        if self._explicit_binary:
            return self._explicit_binary
        managed = find_managed_tool("pymobiledevice3")
        if prefer_managed_tools(self._prefer_managed) and managed:
            return managed
        found = shutil.which("pymobiledevice3")
        if found:
            return found
        return managed

    def require_binary(self) -> str:
        """Return pymobiledevice3 binary path, auto-installing locked version if enabled."""
        exe = self.detect_binary()
        if not exe and self._auto_install:
            exe = ensure_tool_installed(
                "pymobiledevice3",
                prefer_managed=prefer_managed_tools(self._prefer_managed),
                runner=self._runner,
            )
        if not exe:
            raise GrapkDependencyError(
                "pymobiledevice3 executable was not found.",
                hint=(
                    f"Run `grapk.py install pymobiledevice3` to install locked pymobiledevice3 {LOCKED_PYMOBILEDEVICE3_VERSION}, "
                    f"or install manually (`uv tool install pymobiledevice3`) from {PYMOBILEDEVICE3_URL}."
                ),
            )
        return exe

    def get_version(self) -> Optional[str]:
        """Return installed pymobiledevice3 version string if available."""
        exe = self.detect_binary()
        if not exe:
            return None
        res = self._run([exe, "version"], timeout=15)
        combined = _ANSI_RE.sub("", f"{res.stdout}\n{res.stderr}").strip()
        m = _VERSION_RE.search(combined)
        if m:
            return m.group(1)
        return combined.splitlines()[0].strip()[:48] if combined else None

    def _run(self, argv: List[str], *, timeout: int = 120) -> ProcessOutput:
        return self._runner(
            argv,
            timeout=timeout,
            env={"NO_COLOR": "1", "TERM": "dumb"},
        )

    def _map_error(self, res: ProcessOutput, action: str) -> Exception:
        combined = redact_secrets(_ANSI_RE.sub("", f"{res.stdout}\n{res.stderr}".strip()))
        low = combined.lower()

        if any(tok in low for tok in ("nodeviceconnected", "no device connected", "devicenotfound", "device not found")):
            return GrapkNotFoundError(
                f"No matching iOS device connected ({action}): {combined}",
                hint="Connect your iPhone/iPad via USB (or ensure it is unlocked) and run `grapk.py ios devices`.",
            )
        if any(tok in low for tok in ("usbmuxd", "connectionfailedtousbmuxd")):
            return GrapkDependencyError(
                f"Cannot reach usbmuxd service ({action}): {combined}",
                hint="Ensure Apple Mobile Device / usbmuxd daemon is running and reconnect your USB cable.",
            )
        if any(
            tok in low
            for tok in (
                "pairing",
                "invalidhostid",
                "passwordprotected",
                "userdeniedpairing",
                "trust this computer",
                "dialogpending",
            )
        ):
            return GrapkAuthError(
                f"iOS device requires pairing / Trust confirmation ({action}): {combined}",
                hint="Unlock your iPhone/iPad, tap 'Trust This Computer', enter your device passcode, then run `grapk.py ios pair`.",
                details={"requires_pairing": True},
            )
        if res.timed_out or any(tok in low for tok in ("timed out", "connectionterminated")):
            return GrapkTransientError(
                f"Transient USB/network communication error with iOS device ({action}): {combined}",
                hint="Keep the iPhone unlocked and retry.",
            )
        return GrapkExecutionError(
            f"pymobiledevice3 failed during {action} (exit code {res.returncode}): {combined or 'no output'}",
            exit_code=res.returncode or 1,
        )

    def list_devices(self, *, usb_only: bool = False) -> List[Dict[str, Any]]:
        """List usbmuxd-connected iPhones/iPads without forcing pairing."""
        exe = self.require_binary()
        argv = [exe, "usbmux", "list"]
        if usb_only:
            argv.append("--usb")
        res = self._run(argv, timeout=30)
        if res.returncode != 0:
            raise self._map_error(res, "usbmux list")

        parsed = _extract_json(res.stdout)
        if not isinstance(parsed, list):
            return []

        devices: List[Dict[str, Any]] = []
        for entry in parsed:
            if isinstance(entry, str):
                devices.append(
                    {
                        "udid": entry,
                        "name": entry,
                        "product_type": None,
                        "ios_version": None,
                        "connection_type": None,
                    }
                )
                continue
            if not isinstance(entry, dict):
                continue
            udid = entry.get("UniqueDeviceID") or entry.get("Identifier") or entry.get("UDID") or entry.get("serial")
            devices.append(
                {
                    "udid": str(udid or ""),
                    "name": entry.get("DeviceName") or str(udid or "iOS Device"),
                    "product_type": entry.get("ProductType"),
                    "ios_version": entry.get("ProductVersion"),
                    "connection_type": entry.get("ConnectionType"),
                }
            )
        return devices

    def check_pairing(self, *, udid: Optional[str] = None) -> Dict[str, Any]:
        """Check whether the connected iOS device is paired and trusted with this computer."""
        exe = self.require_binary()
        argv = [exe, "lockdown", "info"]
        if udid:
            argv.extend(["--udid", udid])
        res = self._run(argv, timeout=25)
        if res.returncode == 0:
            parsed = _extract_json(res.stdout)
            info = parsed if isinstance(parsed, dict) else {}
            return {
                "paired": True,
                "udid": info.get("UniqueDeviceID") or udid,
                "device_name": info.get("DeviceName"),
                "product_type": info.get("ProductType"),
                "ios_version": info.get("ProductVersion"),
            }
        err = self._map_error(res, "check pairing")
        if isinstance(err, GrapkAuthError):
            return {
                "paired": False,
                "udid": udid,
                "reason": str(err),
                "hint": err.hint,
            }
        raise err

    def pair_device(self, *, udid: Optional[str] = None) -> Dict[str, Any]:
        """Trigger Apple lockdown pairing ('Trust This Computer' + passcode) on the connected device."""
        exe = self.require_binary()
        argv = [exe, "lockdown", "pair"]
        if udid:
            argv.extend(["--udid", udid])
        res = self._run(argv, timeout=90)
        if res.returncode != 0:
            raise self._map_error(res, "lockdown pair")

        post_info = self.check_pairing(udid=udid)
        return {
            "paired": True,
            "udid": post_info.get("udid") or udid,
            "device_name": post_info.get("device_name"),
            "product_type": post_info.get("product_type"),
            "ios_version": post_info.get("ios_version"),
            "detail": "Device paired and trusted successfully.",
        }

    def resolve_target_udid(self, *, udid: Optional[str] = None) -> Dict[str, Any]:
        """Select a connected device UDID or fail clearly if none or multiple require selection."""
        devices = self.list_devices()
        if not devices:
            raise GrapkNotFoundError(
                "No iOS device detected via usbmuxd.",
                hint="Connect your iPhone/iPad via USB, unlock the screen, and retry.",
            )
        if udid:
            match = next((d for d in devices if d.get("udid") == udid), None)
            if not match:
                avail = ", ".join(f"{d.get('name')} ({d.get('udid')})" for d in devices)
                raise GrapkNotFoundError(
                    f"iOS device UDID {udid!r} is not connected.",
                    hint=f"Connected devices: {avail}",
                )
            return match
        if len(devices) > 1:
            avail = ", ".join(f"{d.get('name')} ({d.get('udid')})" for d in devices)
            raise GrapkValidationError(
                f"Multiple iOS devices connected ({len(devices)}); specify `--udid <UDID>`.",
                hint=f"Connected devices: {avail}",
            )
        return devices[0]

    def install_ipa(
        self,
        ipa_path: Path,
        *,
        udid: Optional[str] = None,
        auto_pair: bool = True,
        developer: bool = False,
        timeout: int = 600,
    ) -> Dict[str, Any]:
        """Pair (if needed) and install an .ipa file onto a connected iPhone/iPad via pymobiledevice3."""
        resolved_ipa = Path(ipa_path).expanduser().resolve()
        if not resolved_ipa.is_file():
            raise GrapkValidationError(f"IPA file does not exist: {resolved_ipa}")

        exe = self.require_binary()
        target_dev = self.resolve_target_udid(udid=udid)
        target_udid = str(target_dev["udid"])

        pairing_status = self.check_pairing(udid=target_udid)
        paired_now = False
        if not pairing_status.get("paired"):
            if not auto_pair:
                raise GrapkAuthError(
                    f"iOS device {target_dev.get('name') or target_udid} is not paired with this computer.",
                    hint="Unlock your iPhone, tap 'Trust This Computer', and run `grapk.py ios pair` first.",
                    details={"requires_pairing": True, "udid": target_udid},
                )
            pairing_status = self.pair_device(udid=target_udid)
            paired_now = True

        argv = [exe, "apps", "install", "--udid", target_udid]
        if developer:
            argv.append("--developer")
        argv.append(str(resolved_ipa))

        res = self._run(argv, timeout=timeout)
        if res.returncode != 0:
            raise self._map_error(res, f"install {resolved_ipa.name}")

        return {
            "installed": True,
            "ipa_path": str(resolved_ipa),
            "device_udid": target_udid,
            "device_name": pairing_status.get("device_name") or target_dev.get("name"),
            "ios_version": pairing_status.get("ios_version") or target_dev.get("ios_version"),
            "paired_during_install": paired_now,
            "detail": redact_secrets(_ANSI_RE.sub("", f"{res.stdout}\n{res.stderr}".strip())) or "Installed successfully.",
        }
