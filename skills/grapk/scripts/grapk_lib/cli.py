"""Unified CLI entry point for Grapk."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import __author__, __repo_url__, __version__
from .banner import DEFAULT_BANNER_FONT, render_banner
from .doctor import run_doctor
from .download_manager import DownloadManager
from .engines.apkeep import ApkeepAdapter
from .engines.goopdl import GoopdlAdapter
from .engines.grapk import GrapkAdapter
from .engines.ios_device import IosDeviceAdapter
from .engines.ipatool import IpatoolAdapter
from .installer import auto_install_enabled, install_tools, prefer_managed_tools
from .models import (
    APPLE_PLATFORMS,
    DEFAULT_APPLE_PLATFORM,
    DEFAULT_PACKAGING_MODE,
    ENGINE_GOOPDL,
    ENGINE_GRAPK,
    ENGINE_IPATOOL,
    GrapkError,
    GrapkValidationError,
    PACKAGING_MODES,
)
from .output import (
    download_result_to_dict,
    emit_json,
    print_auth_human,
    print_banner_human,
    print_doctor_human,
    print_download_human,
    print_info_human,
    print_install_human,
    print_ios_devices_human,
    print_ios_install_human,
    print_search_human,
)
from .process import redact_secrets
from .resolver import resolve_input
from .router import route_request


def build_parser() -> argparse.ArgumentParser:
    """Construct the Grapk CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="grapk",
        description="Grapk — Universal APK Grabber & Download Orchestrator.",
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"Grapk {__version__} by {__author__} ({__repo_url__})",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # banner
    p_banner = sub.add_parser(
        "banner",
        help="Render the PyFiglet welcome banner with Grapk version, author, and repo URL.",
    )
    p_banner.add_argument(
        "--font",
        default=DEFAULT_BANNER_FONT,
        help=f"PyFiglet font name (default: {DEFAULT_BANNER_FONT}).",
    )
    p_banner.add_argument(
        "--no-auto-install",
        action="store_true",
        help="Do not auto-install pyfiglet if missing (uses built-in fallback art).",
    )
    p_banner.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    # doctor
    p_doc = sub.add_parser("doctor", help="Check Python runtime, engines, permissions, and tools.")
    p_doc.add_argument("--output", "-o", help="Download directory to verify writability.")
    p_doc.add_argument(
        "--install",
        action="store_true",
        help="Automatically install missing locked dependencies (goopdl, apkeep, APKEditor, ipatool).",
    )
    p_doc.add_argument(
        "--prefer-managed",
        action="store_true",
        help="Prefer Grapk-managed locked tools over binaries found on PATH.",
    )
    p_doc.add_argument(
        "--allow-brew-fallback",
        action="store_true",
        help="On macOS without cargo, allow falling back to `brew install apkeep`.",
    )
    p_doc.add_argument("--no-banner", action="store_true", help="Suppress the PyFiglet header banner.")
    p_doc.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    # auth
    p_auth = sub.add_parser("auth", help="Manage or inspect App Store (Apple ID) and Google Play authentication.")
    auth_sub = p_auth.add_subparsers(dest="auth_action", required=True)

    p_auth_status = auth_sub.add_parser("status", help="Inspect current authentication state without exposing secrets.")
    p_auth_status.add_argument("--source", "-s", help="Filter to app-store or google-play.")
    p_auth_status.add_argument("--keychain-passphrase", help="Optional passphrase for ipatool file keychain.")
    _add_runtime_flags(p_auth_status)
    p_auth_status.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    p_auth_login = auth_sub.add_parser("login", help="Sign in to Apple ID via ipatool (supports 2FA and keychain).")
    p_auth_login.add_argument("--email", "-e", required=True, help="Apple ID email address.")
    p_auth_login.add_argument("--auth-code", help="6-digit Apple two-factor authentication code.")
    p_auth_login.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read Apple ID password securely from stdin (otherwise prompts interactively).",
    )
    p_auth_login.add_argument("--keychain-passphrase", help="Optional passphrase for ipatool file keychain.")
    _add_runtime_flags(p_auth_login)
    p_auth_login.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    p_auth_logout = auth_sub.add_parser("logout", help="Sign out and revoke saved Apple ID credentials.")
    p_auth_logout.add_argument("--keychain-passphrase", help="Optional passphrase for ipatool file keychain.")
    _add_runtime_flags(p_auth_logout)
    p_auth_logout.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    # ios device commands (pymobiledevice3)
    p_ios = sub.add_parser("ios", help="Discover, pair, and install .ipa apps onto connected iOS devices.")
    ios_sub = p_ios.add_subparsers(dest="ios_action", required=True)

    p_ios_dev = ios_sub.add_parser("devices", help="List connected iPhones/iPads via pymobiledevice3 usbmux.")
    p_ios_dev.add_argument("--usb", action="store_true", help="Only list USB-connected devices.")
    _add_runtime_flags(p_ios_dev)
    p_ios_dev.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    p_ios_pair = ios_sub.add_parser("pair", help="Pair ('Trust This Computer') with a connected iOS device.")
    p_ios_pair.add_argument("--udid", help="Target iOS device UDID.")
    _add_runtime_flags(p_ios_pair)
    p_ios_pair.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    p_ios_inst = ios_sub.add_parser("install", help="Install a downloaded .ipa onto a connected iOS device.")
    p_ios_inst.add_argument("ipa_path", help="Path to the .ipa file to install.")
    p_ios_inst.add_argument("--udid", help="Target iOS device UDID.")
    p_ios_inst.add_argument("--no-pair", dest="auto_pair", action="store_false", default=True, help="Fail instead of auto-pairing if device is untrusted.")
    p_ios_inst.add_argument("--developer", action="store_true", help="Install as a developer package.")
    _add_runtime_flags(p_ios_inst)
    p_ios_inst.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    # install
    p_inst = sub.add_parser(
        "install",
        help="Install version-locked dependencies (goopdl, apkeep, APKEditor, ipatool, pymobiledevice3) for this PC.",
    )
    p_inst.add_argument(
        "targets",
        nargs="*",
        help="Tools to install: goopdl, apkeep, apkeditor, ipatool, pymobiledevice3, or all (default: all).",
    )
    p_inst.add_argument(
        "--force",
        "-f",
        action="store_true",
        help="Re-download and re-verify even if already cached.",
    )
    p_inst.add_argument(
        "--allow-brew-fallback",
        action="store_true",
        help="On macOS without cargo, allow falling back to `brew install apkeep`.",
    )
    p_inst.add_argument("--no-banner", action="store_true", help="Suppress the PyFiglet header banner.")
    p_inst.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    # search
    p_search = sub.add_parser("search", help="Search applications on a supported source.")
    p_search.add_argument("query", help="Application name or search query.")
    p_search.add_argument("--source", "-s", help="Explicit source (google-play, f-droid, apk-combo, aptoide, app-store).")
    p_search.add_argument("--limit", "-l", type=int, default=10, help="Maximum search results.")
    p_search.add_argument("--arch", "-a", default="arm64", help="Target Android architecture.")
    p_search.add_argument("--platform", choices=APPLE_PLATFORMS, default=DEFAULT_APPLE_PLATFORM, help="Target Apple platform for App Store (default: iphone).")
    p_search.add_argument("--country", "-c", help="2-letter region country code.")
    p_search.add_argument("--proxy", "-p", help="Proxy URL (goopdl).")
    p_search.add_argument("--profile", help="Device profile key/name (goopdl).")
    _add_runtime_flags(p_search)
    p_search.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    # info
    p_info = sub.add_parser("info", help="Show application details from the routed source.")
    p_info.add_argument("target", help="Package ID, Apple App ID, or marketplace URL.")
    p_info.add_argument("--source", "-s", help="Explicit source override.")
    p_info.add_argument("--arch", "-a", default="arm64", help="Target Android architecture.")
    p_info.add_argument("--platform", choices=APPLE_PLATFORMS, default=DEFAULT_APPLE_PLATFORM, help="Target Apple platform for App Store.")
    p_info.add_argument("--country", "-c", help="2-letter region country code.")
    p_info.add_argument("--proxy", "-p", help="Proxy URL (goopdl).")
    p_info.add_argument("--profile", help="Device profile key/name (goopdl).")
    _add_custom_source_flags(p_info)
    _add_runtime_flags(p_info)
    p_info.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    # latest
    p_latest = sub.add_parser("latest", help="Find the newest rollout or available version.")
    p_latest.add_argument("target", help="Package ID, Apple App ID, or marketplace URL.")
    p_latest.add_argument("--source", "-s", help="Explicit source override.")
    p_latest.add_argument("--arch", "-a", default="arm64", help="Target Android architecture.")
    p_latest.add_argument("--platform", choices=APPLE_PLATFORMS, default=DEFAULT_APPLE_PLATFORM, help="Target Apple platform for App Store.")
    p_latest.add_argument("--stable", type=int, default=3, help="goopdl consecutive stable probes.")
    p_latest.add_argument("--country", "-c", help="2-letter region country code.")
    p_latest.add_argument("--proxy", "-p", help="Proxy URL (goopdl).")
    p_latest.add_argument("--profile", help="Device profile key/name (goopdl).")
    _add_custom_source_flags(p_latest)
    _add_runtime_flags(p_latest)
    p_latest.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    # versions
    p_vers = sub.add_parser("versions", help="List available versions or split APKs.")
    p_vers.add_argument("target", help="Package ID, Apple App ID, or marketplace URL.")
    p_vers.add_argument("--source", "-s", help="Explicit source override.")
    p_vers.add_argument("--arch", "-a", help="Target Android architecture filter.")
    p_vers.add_argument("--country", "-c", help="2-letter region country code.")
    _add_custom_source_flags(p_vers)
    _add_runtime_flags(p_vers)
    p_vers.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    # inspect-delivery
    p_insp = sub.add_parser("inspect-delivery", help="Inspect Google Play delivery metadata without downloading.")
    p_insp.add_argument("target", help="Package ID or Google Play URL.")
    p_insp.add_argument("--version", "-v", required=True, type=int, help="Exact version code.")
    p_insp.add_argument("--source", "-s", help="Explicit source (must route to google-play).")
    p_insp.add_argument("--arch", "-a", default="arm64", help="Target Android architecture.")
    p_insp.add_argument("--country", "-c", help="2-letter region country code.")
    p_insp.add_argument("--proxy", "-p", help="Proxy URL.")
    p_insp.add_argument("--profile", help="Device profile key/name.")
    _add_runtime_flags(p_insp)
    p_insp.add_argument("--json", action="store_true", help="Emit structured JSON output.")

    # download
    p_dl = sub.add_parser("download", help="Download an Android application package.")
    _add_download_flags(p_dl)
    _add_runtime_flags(p_dl)
    p_dl.add_argument("target", help="Package ID, pkg@version, or marketplace URL.")

    # bulk
    p_bulk = sub.add_parser("bulk", help="Download multiple applications independently.")
    _add_download_flags(p_bulk, include_version=False)
    _add_runtime_flags(p_bulk)
    p_bulk.add_argument("targets", nargs="*", help="List of package IDs, pkg@version specs, or URLs.")
    p_bulk.add_argument("--file", "-f", help="Text file containing one target per line.")
    p_bulk.add_argument("--concurrency", type=int, default=2, help="Max concurrent downloads (1-3).")

    return parser


def _add_custom_source_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--device-model",
        help="Samsung device model for Galaxy Store (e.g. SM-S928B).",
    )
    p.add_argument(
        "--sdk",
        help="Android SDK API level for Galaxy Store (e.g. 34).",
    )
    p.add_argument(
        "--csc",
        help="Samsung region CSC code for Galaxy Store (e.g. DBT, XID, XAA).",
    )
    p.add_argument(
        "--keychain-passphrase",
        help="Optional passphrase for ipatool file-based keychain storage.",
    )


def _add_runtime_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--no-auto-install",
        action="store_true",
        help="Disable automatic installation of missing goopdl/apkeep/APKEditor dependencies.",
    )
    p.add_argument(
        "--prefer-managed",
        action="store_true",
        help="Prefer Grapk-managed locked tools over binaries found on PATH.",
    )
    p.add_argument(
        "--allow-brew-fallback",
        action="store_true",
        help="On macOS without cargo, allow falling back to `brew install apkeep`.",
    )
    p.add_argument(
        "--no-banner",
        action="store_true",
        help="Suppress the PyFiglet header banner in human-readable output.",
    )


def _add_download_flags(p: argparse.ArgumentParser, *, include_version: bool = True) -> None:
    p.add_argument("--source", "-s", help="Explicit source (google-play, f-droid, apk-pure).")
    if include_version:
        p.add_argument("--version", "-v", help="Exact version code or version name.")
    p.add_argument("--arch", "-a", help="Target Android architecture (arm64, armv7, x86, x86_64, tv, or auto).")
    split_group = p.add_mutually_exclusive_group()
    split_group.add_argument("--splits", dest="splits", action="store_true", default=True, help="Include split APKs (default).")
    split_group.add_argument("--no-splits", "--base-only", dest="splits", action="store_false", help="Download base APK only.")
    p.add_argument(
        "--packaging",
        choices=PACKAGING_MODES,
        default=DEFAULT_PACKAGING_MODE,
        help="Split APK packaging mode: splits (default unmodified files), bundle (single .apks ZIP), or merge (opt-in single .apk via APKEditor).",
    )
    p.add_argument(
        "--acknowledge-merge-resign",
        action="store_true",
        help="Required confirmation for --packaging merge (acknowledges repackaging & re-signing).",
    )
    p.add_argument("--apkeditor-jar", help="Optional path to APKEditor.jar for --packaging merge.")
    p.add_argument("--extras", action="store_true", help="Include OBB / Play Asset Delivery packs (goopdl).")
    p.add_argument("--locale", "-l", help="Extra comma-separated language splits (goopdl).")
    p.add_argument("--dm", action="store_true", help="Include DEX metadata (.dm) files (goopdl).")
    p.add_argument("--output", "-o", help="Custom output directory (default: ~/Downloads/Grapk).")
    p.add_argument(
        "--acknowledge-apkpure-risk",
        action="store_true",
        help="Required explicit acknowledgment of EFF APKPure malware/modification warning.",
    )
    p.add_argument("--fast", action="store_true", help="Use goopdl fast-download (high-volume single-token mode).")
    p.add_argument("--country", "-c", help="2-letter region country code (goopdl).")
    p.add_argument("--proxy", "-p", help="Proxy URL (goopdl).")
    p.add_argument("--profile", help="Device profile key/name (goopdl).")
    p.add_argument(
        "--allow-apkeep-google-play-fallback",
        action="store_true",
        help="Explicit opt-in to route Google Play through apkeep (disabled by default).",
    )
    p.add_argument("--apkeep-ini", help="Optional apkeep.ini credential file path for explicit fallback.")
    p.add_argument(
        "--platform",
        choices=APPLE_PLATFORMS,
        default=DEFAULT_APPLE_PLATFORM,
        help="Target Apple platform for App Store downloads (default: iphone).",
    )
    purchase_group = p.add_mutually_exclusive_group()
    purchase_group.add_argument(
        "--purchase",
        dest="purchase",
        action="store_true",
        default=True,
        help="Acquire free App Store license automatically before downloading (default for app-store).",
    )
    purchase_group.add_argument(
        "--no-purchase",
        dest="purchase",
        action="store_false",
        help="Do not pass --purchase when downloading from Apple App Store.",
    )
    p.add_argument(
        "--install-device",
        action="store_true",
        help="Automatically pair and install downloaded .ipa onto a connected iPhone/iPad via pymobiledevice3.",
    )
    p.add_argument(
        "--no-install-prompt",
        action="store_true",
        help="Skip interactive terminal prompt asking whether to install downloaded .ipa onto a connected iPhone/iPad.",
    )
    p.add_argument("--udid", help="Target iOS device UDID when installing downloaded .ipa.")
    _add_custom_source_flags(p)
    p.add_argument("--json", action="store_true", help="Emit structured JSON output.")


def _maybe_print_cli_banner(args: argparse.Namespace, *, allow_auto_install: bool) -> None:
    if getattr(args, "json", False) or getattr(args, "no_banner", False):
        return
    if (os.environ.get("GRAPK_NO_BANNER") or "").strip().lower() in ("1", "true", "yes", "on"):
        return
    banner_data = render_banner(auto_install=allow_auto_install, allow_fallback=True)
    print_banner_human(banner_data)
    print()


def _prompt_and_install_ipa(
    ipa_path: Path,
    *,
    ios_adapter: IosDeviceAdapter,
    explicit_udid: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Interactively ask whether to install a downloaded .ipa onto a connected iOS device."""
    ans = input(f"\nInstall {ipa_path.name} to a connected iPhone/iPad via pymobiledevice3? [y/N]: ").strip().lower()
    if ans not in ("y", "yes"):
        return None

    chosen_udid = explicit_udid
    if not chosen_udid:
        devices = ios_adapter.list_devices()
        if not devices:
            raise GrapkValidationError(
                "No iPhone/iPad detected via USB.",
                hint="Connect your iPhone/iPad via USB, unlock it, and run `grapk.py ios install ...`.",
            )
        if len(devices) == 1:
            chosen_udid = str(devices[0]["udid"])
        else:
            print("\nSelect target iOS device:")
            for idx, dev in enumerate(devices, start=1):
                print(f"  {idx}. {dev.get('name')} ({dev.get('product_type')}, iOS {dev.get('ios_version')}) [{dev.get('udid')}]")
            pick = input("Device number [1]: ").strip() or "1"
            if not pick.isdigit() or not (1 <= int(pick) <= len(devices)):
                raise GrapkValidationError(f"Invalid device selection: {pick!r}.")
            chosen_udid = str(devices[int(pick) - 1]["udid"])

    pairing = ios_adapter.check_pairing(udid=chosen_udid)
    if not pairing.get("paired"):
        print("Device is not paired yet. Unlock your iPhone/iPad and tap 'Trust This Computer' when prompted...")
        ios_adapter.pair_device(udid=chosen_udid)

    return ios_adapter.install_ipa(ipa_path, udid=chosen_udid, auto_pair=False)


def _handle_command(
    args: argparse.Namespace,
    *,
    goopdl: Optional[GoopdlAdapter] = None,
    apkeep: Optional[ApkeepAdapter] = None,
    grapk_engine: Optional[GrapkAdapter] = None,
    ipatool: Optional[IpatoolAdapter] = None,
    ios_device: Optional[IosDeviceAdapter] = None,
    manager: Optional[DownloadManager] = None,
) -> int:
    eff_auto_install = auto_install_enabled(False if getattr(args, "no_auto_install", False) else None)
    eff_prefer_managed = prefer_managed_tools(True if getattr(args, "prefer_managed", False) else None)
    eff_allow_brew = bool(getattr(args, "allow_brew_fallback", False))
    injected_mocks = (
        goopdl is not None
        or apkeep is not None
        or grapk_engine is not None
        or ipatool is not None
        or ios_device is not None
        or manager is not None
    )

    if args.command == "banner":
        banner_data = render_banner(
            font=args.font,
            auto_install=eff_auto_install,
            allow_fallback=True,
        )
        payload = {
            "tool": "Grapk",
            "command": "banner",
            "status": "ok",
            **banner_data,
        }
        if args.json:
            emit_json(payload)
        else:
            print_banner_human(payload)
        return 0

    _maybe_print_cli_banner(args, allow_auto_install=(eff_auto_install and not injected_mocks))

    if args.command == "install":
        report = install_tools(
            args.targets,
            force=args.force,
            allow_brew_fallback=eff_allow_brew,
        )
        payload = {
            "tool": "Grapk",
            "command": "install",
            "status": "ok" if report["failed_count"] == 0 else "partial",
            **report,
        }
        if args.json:
            emit_json(payload)
        else:
            print_install_human(payload)
        return 0 if report["failed_count"] == 0 else 1

    goopdl_adapter = goopdl or GoopdlAdapter(
        auto_install=eff_auto_install,
        prefer_managed=eff_prefer_managed,
    )
    apkeep_adapter = apkeep or ApkeepAdapter(
        auto_install=eff_auto_install,
        prefer_managed=eff_prefer_managed,
        allow_brew_fallback=eff_allow_brew,
    )
    grapk_adapter = grapk_engine or GrapkAdapter()
    ipatool_adapter = ipatool or IpatoolAdapter(
        auto_install=eff_auto_install,
        prefer_managed=eff_prefer_managed,
        keychain_passphrase=getattr(args, "keychain_passphrase", None),
    )
    ios_adapter = ios_device or IosDeviceAdapter(
        auto_install=eff_auto_install,
        prefer_managed=eff_prefer_managed,
    )
    dl_manager = manager or DownloadManager(
        goopdl=goopdl_adapter,
        apkeep=apkeep_adapter,
        grapk_engine=grapk_adapter,
        ipatool=ipatool_adapter,
        auto_install=eff_auto_install,
        prefer_managed=eff_prefer_managed,
        allow_brew_fallback=eff_allow_brew,
    )

    if args.command == "auth":
        kp = getattr(args, "keychain_passphrase", None)
        if args.auth_action == "status":
            src_filter = (getattr(args, "source", None) or "").strip().lower()
            auth_payload: Dict[str, Any] = {
                "tool": "Grapk",
                "command": "auth",
                "action": "status",
                "status": "ok",
            }
            if not src_filter or src_filter in ("app-store", "appstore", "ios", "apple", "ipa"):
                auth_payload["app_store"] = ipatool_adapter.auth_status(keychain_passphrase=kp)
            if not src_filter or src_filter in ("google-play", "googleplay", "play", "gplay"):
                auth_payload["google_play"] = goopdl_adapter.auth_status()
        elif args.auth_action == "login":
            pw: Optional[str] = None
            if getattr(args, "password_stdin", False):
                pw = sys.stdin.readline().rstrip("\r\n")
            acc = ipatool_adapter.auth_login(
                email=args.email,
                password=pw,
                auth_code=args.auth_code,
                interactive=(not getattr(args, "json", False) and not getattr(args, "password_stdin", False)),
                keychain_passphrase=kp,
            )
            auth_payload = {
                "tool": "Grapk",
                "command": "auth",
                "action": "login",
                "status": "ok",
                "source": {"id": SOURCE_APP_STORE, "name": "Apple App Store"},
                "account": acc,
            }
        else:
            rev = ipatool_adapter.auth_revoke(keychain_passphrase=kp)
            auth_payload = {
                "tool": "Grapk",
                "command": "auth",
                "action": "logout",
                "status": "ok",
                **rev,
            }
        if args.json:
            emit_json(auth_payload)
        else:
            print_auth_human(auth_payload)
        return 0

    if args.command == "doctor":
        report = run_doctor(
            output_root=args.output,
            goopdl=goopdl_adapter,
            apkeep=apkeep_adapter,
            grapk_engine=grapk_adapter,
            ipatool=ipatool_adapter,
            ios_device=ios_adapter,
            auto_install=bool(args.install),
            allow_brew_fallback=eff_allow_brew,
        )
        if args.json:
            emit_json({"tool": "Grapk", "command": "doctor", "status": "ok" if report["healthy"] else "warn", **report})
        else:
            print_doctor_human(report)
        return 0 if report["healthy"] else 1

    if args.command == "ios":
        if args.ios_action == "devices":
            devices = ios_adapter.list_devices(usb_only=bool(args.usb))
            payload = {
                "tool": "Grapk",
                "command": "ios",
                "action": "devices",
                "status": "ok",
                "devices": devices,
            }
            if args.json:
                emit_json(payload)
            else:
                print_ios_devices_human(devices)
            return 0
        if args.ios_action == "pair":
            pair_res = ios_adapter.pair_device(udid=args.udid)
            payload = {
                "tool": "Grapk",
                "command": "ios",
                "action": "pair",
                "status": "ok",
                **pair_res,
            }
            if args.json:
                emit_json(payload)
            else:
                print(
                    f"Paired iOS device: {pair_res.get('device_name') or pair_res.get('udid')} "
                    f"(UDID: {pair_res.get('udid')}, iOS {pair_res.get('ios_version') or 'unknown'})"
                )
            return 0
        inst_res = ios_adapter.install_ipa(
            Path(args.ipa_path),
            udid=args.udid,
            auto_pair=bool(args.auto_pair),
            developer=bool(args.developer),
        )
        payload = {
            "tool": "Grapk",
            "command": "ios",
            "action": "install",
            "status": "ok",
            **inst_res,
        }
        if args.json:
            emit_json(payload)
        else:
            print_ios_install_human(inst_res)
        return 0

    if args.command == "search":
        resolved = resolve_input(args.query, grapk_engine=grapk_adapter)
        routing = route_request(
            resolved,
            explicit_source=args.source,
            supported_apkeep_sources=apkeep_adapter.discover_sources(),
            grapk_engine=grapk_adapter,
        )
        if routing.engine == ENGINE_GOOPDL:
            results = goopdl_adapter.search(
                args.query,
                limit=args.limit,
                arch=args.arch,
                country=args.country,
                proxy=args.proxy,
                profile=args.profile,
            )
            payload: Dict[str, Any] = {
                "tool": "Grapk",
                "command": "search",
                "status": "ok",
                "supported": True,
                "source": {"id": routing.source_id, "name": routing.source_name},
                "engine": routing.engine,
                "query": args.query,
                "results": results,
            }
        else:
            if routing.engine == ENGINE_GRAPK:
                search_res = grapk_adapter.search(
                    args.query,
                    source=routing.source_id,
                    limit=args.limit,
                )
            elif routing.engine == ENGINE_IPATOOL:
                search_res = ipatool_adapter.search(
                    args.query,
                    limit=args.limit,
                    platform=args.platform,
                    country=args.country,
                )
            else:
                search_res = apkeep_adapter.search(
                    args.query,
                    source=routing.apkeep_source_arg or routing.source_id,
                    limit=args.limit,
                )
            payload = {
                "tool": "Grapk",
                "command": "search",
                "status": "ok" if search_res["supported"] else "unsupported",
                "supported": search_res["supported"],
                "source": {"id": routing.source_id, "name": routing.source_name},
                "engine": routing.engine,
                "query": args.query,
                "results": search_res["results"],
            }
            if "discovery_method" in search_res:
                payload["discovery_method"] = search_res["discovery_method"]
            if "message" in search_res:
                payload["message"] = search_res["message"]
        if args.json:
            emit_json(payload)
        else:
            print_search_human(payload)
        return 0

    if args.command == "info":
        resolved = resolve_input(args.target, grapk_engine=grapk_adapter)
        routing = route_request(
            resolved,
            explicit_source=args.source,
            supported_apkeep_sources=apkeep_adapter.discover_sources(),
            grapk_engine=grapk_adapter,
        )
        target_ref = (
            resolved.package_id
            or (resolved.app_id if routing.engine == ENGINE_IPATOOL else None)
            or (resolved.source_url if routing.engine == ENGINE_GRAPK else None)
        )
        if not target_ref or (resolved.is_query and not (routing.engine == ENGINE_IPATOOL and resolved.app_id)):
            raise GrapkValidationError(
                f"info requires a package ID or store URL, got query {args.target!r}."
            )
        if routing.engine == ENGINE_GOOPDL:
            info = goopdl_adapter.info(
                resolved.package_id,
                arch=args.arch,
                country=args.country,
                proxy=args.proxy,
                profile=args.profile,
            )
        elif routing.engine == ENGINE_IPATOOL:
            info = ipatool_adapter.info(
                target_ref,
                country=args.country or resolved.country,
                platform=args.platform,
                keychain_passphrase=getattr(args, "keychain_passphrase", None),
            )
        elif routing.engine == ENGINE_GRAPK:
            info = grapk_adapter.info(
                target_ref,
                source=routing.source_id,
                arch=args.arch,
                country=args.country,
                device_model=args.device_model,
                sdk=args.sdk,
                csc=args.csc,
            )
        else:
            info = apkeep_adapter.info(
                resolved.package_id,
                source=routing.apkeep_source_arg or routing.source_id,
                arch=args.arch if args.arch != "arm64" else None,
            )
        payload = {
            "tool": "Grapk",
            "command": "info",
            "status": "ok",
            "source": {"id": routing.source_id, "name": routing.source_name},
            "engine": routing.engine,
            "info": info,
        }
        if args.json:
            emit_json(payload)
        else:
            print_info_human(payload)
        return 0

    if args.command == "latest":
        resolved = resolve_input(args.target, grapk_engine=grapk_adapter)
        routing = route_request(
            resolved,
            explicit_source=args.source,
            supported_apkeep_sources=apkeep_adapter.discover_sources(),
            grapk_engine=grapk_adapter,
        )
        target_ref = (
            resolved.package_id
            or (resolved.app_id if routing.engine == ENGINE_IPATOOL else None)
            or (resolved.source_url if routing.engine == ENGINE_GRAPK else None)
        )
        if not target_ref or (resolved.is_query and not (routing.engine == ENGINE_IPATOOL and resolved.app_id)):
            raise GrapkValidationError(f"latest requires a package ID or store URL, got {args.target!r}.")
        if routing.engine == ENGINE_GOOPDL:
            latest_data = goopdl_adapter.latest(
                resolved.package_id,
                arch=args.arch,
                country=args.country,
                stable=args.stable,
                proxy=args.proxy,
                profile=args.profile,
            )
        elif routing.engine == ENGINE_IPATOOL:
            versions = ipatool_adapter.list_versions(
                target_ref,
                keychain_passphrase=getattr(args, "keychain_passphrase", None),
            )
            top = versions[0] if versions else {}
            latest_data = {
                "package_id": resolved.package_id or target_ref,
                "latest_version_name": top.get("version_name"),
                "latest_version_code": top.get("version_code"),
                "versions_count": len(versions),
                "discovery_method": "ipatool App Store version list",
            }
        elif routing.engine == ENGINE_GRAPK:
            versions = grapk_adapter.list_versions(
                target_ref,
                source=routing.source_id,
                arch=args.arch,
                country=args.country,
                device_model=args.device_model,
                sdk=args.sdk,
                csc=args.csc,
            )
            top = versions[0] if versions else {}
            latest_data = {
                "package_id": resolved.package_id or target_ref,
                "latest_version_name": top.get("version_name"),
                "latest_version_code": top.get("version_code"),
                "versions_count": len(versions),
                "discovery_method": f"grapk custom adapter ({routing.source_id})",
            }
        else:
            versions = apkeep_adapter.list_versions(
                resolved.package_id,
                source=routing.apkeep_source_arg or routing.source_id,
            )
            top = versions[0] if versions else {}
            latest_data = {
                "package_id": resolved.package_id,
                "latest_version_name": top.get("version_name"),
                "latest_version_code": top.get("version_code"),
                "versions_count": len(versions),
                "discovery_method": f"apkeep version listing ({routing.source_id})",
            }
        payload = {
            "tool": "Grapk",
            "command": "latest",
            "status": "ok",
            "source": {"id": routing.source_id, "name": routing.source_name},
            "engine": routing.engine,
            **latest_data,
        }
        if args.json:
            emit_json(payload)
        else:
            print(f"Package ID    : {latest_data['package_id']}")
            print(f"Source        : {routing.source_name} (Engine: {routing.engine})")
            print(f"Latest version: {latest_data.get('latest_version_name') or 'unknown'} ({latest_data.get('latest_version_code') or 'unknown'})")
            print(f"Method        : {latest_data.get('discovery_method')}")
        return 0

    if args.command == "versions":
        resolved = resolve_input(args.target, grapk_engine=grapk_adapter)
        routing = route_request(
            resolved,
            explicit_source=args.source,
            supported_apkeep_sources=apkeep_adapter.discover_sources(),
            grapk_engine=grapk_adapter,
        )
        target_ref = (
            resolved.package_id
            or (resolved.app_id if routing.engine == ENGINE_IPATOOL else None)
            or (resolved.source_url if routing.engine == ENGINE_GRAPK else None)
        )
        if not target_ref or (resolved.is_query and not (routing.engine == ENGINE_IPATOOL and resolved.app_id)):
            raise GrapkValidationError(f"versions requires a package ID or store URL, got {args.target!r}.")
        if routing.engine == ENGINE_GOOPDL:
            info = goopdl_adapter.info(resolved.package_id, arch=args.arch or "arm64")
            splits = goopdl_adapter.list_splits(resolved.package_id, arch=args.arch or "arm64")
            payload = {
                "tool": "Grapk",
                "command": "versions",
                "status": "ok",
                "source": {"id": routing.source_id, "name": routing.source_name},
                "engine": routing.engine,
                "package_id": resolved.package_id,
                "current_version": {
                    "version_name": info.get("version_name"),
                    "version_code": info.get("version_code"),
                },
                "available_splits": splits,
                "limitation": "Google Play does not expose a historical version catalog; pass a known version code to download or run `latest` to probe regional rollout.",
            }
        elif routing.engine == ENGINE_IPATOOL:
            versions = ipatool_adapter.list_versions(
                target_ref,
                keychain_passphrase=getattr(args, "keychain_passphrase", None),
            )
            payload = {
                "tool": "Grapk",
                "command": "versions",
                "status": "ok",
                "source": {"id": routing.source_id, "name": routing.source_name},
                "engine": routing.engine,
                "package_id": resolved.package_id or target_ref,
                "versions": versions,
            }
        elif routing.engine == ENGINE_GRAPK:
            versions = grapk_adapter.list_versions(
                target_ref,
                source=routing.source_id,
                arch=args.arch,
                country=args.country,
                device_model=args.device_model,
                sdk=args.sdk,
                csc=args.csc,
            )
            payload = {
                "tool": "Grapk",
                "command": "versions",
                "status": "ok",
                "source": {"id": routing.source_id, "name": routing.source_name},
                "engine": routing.engine,
                "package_id": resolved.package_id or target_ref,
                "versions": versions,
            }
        else:
            versions = apkeep_adapter.list_versions(
                resolved.package_id,
                source=routing.apkeep_source_arg or routing.source_id,
                arch=args.arch,
            )
            payload = {
                "tool": "Grapk",
                "command": "versions",
                "status": "ok",
                "source": {"id": routing.source_id, "name": routing.source_name},
                "engine": routing.engine,
                "package_id": resolved.package_id,
                "versions": versions,
            }
        if args.json:
            emit_json(payload)
        else:
            print(f"Versions for {resolved.package_id} ({routing.source_name} via {routing.engine})")
            if "versions" in payload:
                if not payload["versions"]:
                    print("- No versions reported.")
                for v in payload["versions"]:
                    vc = f" ({v['version_code']})" if v.get("version_code") else ""
                    print(f"- {v.get('version_name')}{vc}")
            else:
                cv = payload["current_version"]
                print(f"- Current: {cv.get('version_name')} ({cv.get('version_code')})")
                print(f"- Splits ({len(payload['available_splits'])}): {', '.join(payload['available_splits']) or 'none'}")
                print(f"- Note: {payload['limitation']}")
        return 0

    if args.command == "inspect-delivery":
        resolved = resolve_input(args.target)
        routing = route_request(
            resolved,
            explicit_source=args.source,
            supported_apkeep_sources=apkeep_adapter.discover_sources(),
        )
        if routing.engine != ENGINE_GOOPDL:
            raise GrapkValidationError(
                f"inspect-delivery is only supported for Google Play (goopdl), not {routing.source_name}."
            )
        if not resolved.package_id:
            raise GrapkValidationError(f"inspect-delivery requires a package ID, got {args.target!r}.")
        delivery = goopdl_adapter.inspect_delivery(
            resolved.package_id,
            version_code=args.version,
            arch=args.arch,
            country=args.country,
            proxy=args.proxy,
            profile=args.profile,
        )
        payload = {
            "tool": "Grapk",
            "command": "inspect-delivery",
            "status": "ok",
            "source": {"id": routing.source_id, "name": routing.source_name},
            "engine": routing.engine,
            "delivery": delivery,
        }
        if args.json:
            emit_json(payload)
        else:
            print(f"Delivery inspection for {delivery.get('package')} (arch={delivery.get('requested_architecture')})")
            print(f"- Delivered ABIs: {', '.join(delivery.get('delivered_abis') or []) or 'none'}")
            print(f"- Architecture mismatch: {delivery.get('architecture_mismatch')}")
            print(f"- Splits: {', '.join(delivery.get('splits') or [])}")
        return 0

    if args.command == "download":
        res = dl_manager.download_single(
            args.target,
            explicit_source=args.source,
            version=args.version,
            arch=args.arch,
            splits=args.splits,
            extras=args.extras,
            locale=args.locale,
            dm=args.dm,
            output_root=args.output,
            packaging=args.packaging,
            acknowledge_apkpure_risk=args.acknowledge_apkpure_risk,
            acknowledge_merge_resign=args.acknowledge_merge_resign,
            apkeditor_jar=args.apkeditor_jar,
            fast=args.fast,
            country=args.country,
            proxy=args.proxy,
            profile=args.profile,
            allow_apkeep_google_play_fallback=args.allow_apkeep_google_play_fallback,
            apkeep_ini=Path(args.apkeep_ini).expanduser() if args.apkeep_ini else None,
            device_model=args.device_model,
            sdk=args.sdk,
            csc=args.csc,
            platform=args.platform,
            purchase=args.purchase,
            keychain_passphrase=getattr(args, "keychain_passphrase", None),
        )
        primary_ipa = next((a.path for a in res.artifacts if a.artifact_type == "ipa"), None)
        device_install: Optional[Dict[str, Any]] = None
        if primary_ipa is not None and getattr(args, "install_device", False):
            device_install = ios_adapter.install_ipa(
                primary_ipa,
                udid=getattr(args, "udid", None),
                auto_pair=True,
            )

        if args.json:
            dl_payload: Dict[str, Any] = {
                "tool": "Grapk",
                "command": "download",
                "status": "ok",
                **download_result_to_dict(res),
            }
            if device_install is not None:
                dl_payload["device_install"] = device_install
            emit_json(dl_payload)
        else:
            print_download_human(res)
            if device_install is not None:
                print_ios_install_human(device_install)
            elif (
                primary_ipa is not None
                and not getattr(args, "no_install_prompt", False)
                and sys.stdin.isatty()
            ):
                prompted_res = _prompt_and_install_ipa(
                    primary_ipa,
                    ios_adapter=ios_adapter,
                    explicit_udid=getattr(args, "udid", None),
                )
                if prompted_res is not None:
                    print_ios_install_human(prompted_res)
        return 0

    if args.command == "bulk":
        targets: List[str] = list(args.targets or [])
        if args.file:
            file_path = Path(args.file).expanduser()
            if not file_path.is_file():
                raise GrapkValidationError(f"Bulk target file does not exist: {file_path}")
            for line in file_path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    targets.append(stripped)
        summary = dl_manager.download_bulk(
            targets,
            concurrency=args.concurrency,
            explicit_source=args.source,
            arch=args.arch,
            splits=args.splits,
            extras=args.extras,
            locale=args.locale,
            dm=args.dm,
            output_root=args.output,
            packaging=args.packaging,
            acknowledge_apkpure_risk=args.acknowledge_apkpure_risk,
            acknowledge_merge_resign=args.acknowledge_merge_resign,
            apkeditor_jar=args.apkeditor_jar,
            fast=args.fast,
            country=args.country,
            proxy=args.proxy,
            profile=args.profile,
            allow_apkeep_google_play_fallback=args.allow_apkeep_google_play_fallback,
            apkeep_ini=Path(args.apkeep_ini).expanduser() if args.apkeep_ini else None,
            device_model=args.device_model,
            sdk=args.sdk,
            csc=args.csc,
            platform=args.platform,
            purchase=args.purchase,
            keychain_passphrase=getattr(args, "keychain_passphrase", None),
        )
        serialized_items = []
        for entry in summary["items"]:
            if entry["status"] == "succeeded":
                serialized_items.append(
                    {
                        "target": entry["target"],
                        "status": "succeeded",
                        **download_result_to_dict(entry["result"]),
                    }
                )
            else:
                serialized_items.append(entry)

        payload = {
            "tool": "Grapk",
            "command": "bulk",
            "status": "ok" if summary["failed_count"] == 0 else "partial",
            "total": summary["total"],
            "succeeded_count": summary["succeeded_count"],
            "failed_count": summary["failed_count"],
            "concurrency": summary["concurrency"],
            "items": serialized_items,
        }
        if args.json:
            emit_json(payload)
        else:
            print(
                f"Bulk download finished: {summary['succeeded_count']}/{summary['total']} succeeded, "
                f"{summary['failed_count']} failed (concurrency={summary['concurrency']})"
            )
            for item in summary["items"]:
                if item["status"] == "succeeded":
                    r = item["result"]
                    print(f"  [OK] {item['target']} -> {r.output_dir} ({r.source_name})")
                else:
                    print(f"  [FAIL] {item['target']} -> {redact_secrets(item['error'])}")
        return 0 if summary["failed_count"] == 0 else 1

    raise GrapkValidationError(f"Unknown command: {args.command}")


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    goopdl: Optional[GoopdlAdapter] = None,
    apkeep: Optional[ApkeepAdapter] = None,
    grapk_engine: Optional[GrapkAdapter] = None,
    ipatool: Optional[IpatoolAdapter] = None,
    ios_device: Optional[IosDeviceAdapter] = None,
    manager: Optional[DownloadManager] = None,
) -> int:
    """CLI main entry point returning an integer exit code."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    want_json = bool(getattr(args, "json", False))

    try:
        return _handle_command(
            args,
            goopdl=goopdl,
            apkeep=apkeep,
            grapk_engine=grapk_engine,
            ipatool=ipatool,
            ios_device=ios_device,
            manager=manager,
        )
    except GrapkError as exc:
        msg = redact_secrets(str(exc))
        hint = redact_secrets(exc.hint) if exc.hint else None
        if want_json:
            err_payload: Dict[str, Any] = {
                "tool": "Grapk",
                "command": args.command,
                "status": "error",
                "error": msg,
                "error_type": type(exc).__name__,
                "exit_code": exc.exit_code,
                "hint": hint,
            }
            if exc.details:
                err_payload["details"] = exc.details
            emit_json(err_payload)
        else:
            print(f"Error: {msg}", file=sys.stderr)
            if hint:
                print(f"Hint: {hint}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
