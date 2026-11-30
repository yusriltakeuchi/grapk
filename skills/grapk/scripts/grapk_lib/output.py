"""Human-readable and --json output formatters for Grapk."""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List

from .models import DownloadResult
from .process import redact_secrets


def format_bytes(size: int) -> str:
    """Format byte counts into readable units."""
    val = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0 or unit == "GB":
            return f"{int(val)} B" if unit == "B" else f"{val:.2f} {unit}"
        val /= 1024.0
    return f"{size} B"


def _scrub(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_secrets(obj)
    if isinstance(obj, list):
        return [_scrub(i) for i in obj]
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items()}
    return obj


def emit_json(payload: Dict[str, Any], *, stream: Any = None) -> None:
    """Write a consistent, secret-scrubbed JSON object to stdout."""
    out = stream or sys.stdout
    out.write(json.dumps(_scrub(payload), indent=2, ensure_ascii=False) + "\n")


def download_result_to_dict(res: DownloadResult) -> Dict[str, Any]:
    """Serialize a DownloadResult into the standardized Grapk JSON schema."""
    total_size = sum(item.size_bytes for item in res.artifacts)
    return {
        "success": res.success,
        "application": res.application_name,
        "package_id": res.package_id,
        "source": {
            "id": res.source_id,
            "name": res.source_name,
        },
        "engine": res.engine,
        "version_name": res.version_name,
        "version_code": res.version_code,
        "architecture": res.architecture,
        "architecture_defaulted": res.architecture_defaulted,
        "packaging_mode": res.packaging_mode,
        "output_directory": str(res.output_dir),
        "manifest_path": str(res.manifest_path) if res.manifest_path else None,
        "total_size_bytes": total_size,
        "files": [
            {
                "name": item.name,
                "relative_path": item.relative_path,
                "artifact_type": item.artifact_type,
                "size_bytes": item.size_bytes,
                "sha256": item.sha256,
                "source_verified": item.source_verified,
                "repackaged": item.repackaged,
                "verification_note": item.verification_note,
            }
            for item in res.artifacts
        ],
        "verification": {
            "download_complete": res.verification.download_complete,
            "files_exist": res.verification.files_exist,
            "files_non_empty": res.verification.files_non_empty,
            "local_sha256_computed": res.verification.local_sha256_computed,
            "source_digest_verified": res.verification.source_digest_verified,
            "package_metadata_inspected": res.verification.package_metadata_inspected,
            "signature_inspected": res.verification.signature_inspected,
            "notes": res.verification.notes,
            "apk_inspection": res.verification.apk_inspection,
        },
        "install_command": res.install_command,
        "warnings": res.warnings,
    }


def print_banner_human(payload: Dict[str, Any]) -> None:
    """Render the Grapk PyFiglet welcome banner."""
    print(payload["banner"])


def print_doctor_human(report: Dict[str, Any]) -> None:
    """Render the `grapk.py doctor` human report."""
    print("Grapk Environment Check\n")
    for item in report.get("checks", []):
        print(f"[{item['level']}] {item['name']}: {item['detail']}")
        if item.get("action"):
            print(f"       -> {item['action']}")


def print_install_human(report: Dict[str, Any]) -> None:
    """Render the `grapk.py install` human report."""
    print(
        f"Grapk Tool Installer ({report['host_os']}/{report['host_arch']}) -> {report['tools_directory']}\n"
    )
    for item in report.get("items", []):
        if item["status"] == "succeeded":
            tag = "cached" if item.get("already_installed") else "installed"
            lock_note = "locked" if item.get("version_locked", True) else "unpinned-fallback"
            print(
                f"[OK] {item['tool']} {item.get('detected_version') or item['version']} "
                f"({tag}, {lock_note}, {item['method']}) -> {item['path']}"
            )
            for warn in item.get("warnings") or []:
                print(f"     [WARN] {redact_secrets(warn)}")
        else:
            print(f"[FAIL] {item['tool']} ({item['version']}): {redact_secrets(item['error'])}")
            if item.get("hint"):
                print(f"       -> {redact_secrets(item['hint'])}")


def print_search_human(payload: Dict[str, Any]) -> None:
    """Render search results in a clean table."""
    results: List[Dict[str, Any]] = payload.get("results") or []
    print(f"Search Source: {payload['source']['name']} (Engine: {payload['engine']})")
    if payload.get("supported") is False:
        print(f"Limitation: {payload.get('message')}")
        return
    if not results:
        print("No matching applications found.")
        return
    print(f"{'#':<4} {'Application':<34} {'Package ID':<38} {'Store URL'}")
    print("-" * 110)
    for row in results:
        title = str(row.get("title") or "")[:32]
        pkg = str(row.get("package_id") or "")[:36]
        url = str(row.get("store_url") or "")
        print(f"{str(row.get('rank', '')):<4} {title:<34} {pkg:<38} {url}")


def print_info_human(payload: Dict[str, Any]) -> None:
    """Render application info cleanly without inventing missing fields."""
    info = payload["info"]
    print(f"Application  : {info.get('name') or info.get('package_id')}")
    print(f"Package ID   : {info.get('package_id')}")
    print(f"Source       : {payload['source']['name']} (Engine: {payload['engine']})")
    print(f"Developer    : {info.get('developer') or 'unavailable'}")
    print(f"Version      : {info.get('version_name') or 'unavailable'}")
    print(f"Version code : {info.get('version_code') or 'unavailable'}")
    print(f"Rating       : {info.get('rating') or 'unavailable'}")
    print(f"Downloads    : {info.get('downloads') or 'unavailable'}")
    print(f"Store URL    : {info.get('store_url') or 'unavailable'}")
    if info.get("metadata_note"):
        print(f"Note         : {info['metadata_note']}")


def print_auth_human(payload: Dict[str, Any]) -> None:
    """Render authentication status or login summary without leaking credentials."""
    action = payload.get("action", "status")
    print(f"Grapk Authentication ({action})\n")
    if "app_store" in payload:
        app_store = payload["app_store"]
        state = "logged in" if app_store.get("logged_in") else "logged out"
        if not app_store.get("available"):
            state = "ipatool not installed"
        who = f" ({app_store['email']})" if app_store.get("email") else ""
        print(f"- Apple App Store (ipatool): {state}{who}")
        if app_store.get("store_front"):
            print(f"  Storefront: {app_store['store_front']}  DSID: {app_store.get('directory_services_id') or 'n/a'}")
    if "google_play" in payload:
        gp = payload["google_play"]
        print(f"- Google Play (goopdl): {gp.get('mode', 'unknown')}")
    if "account" in payload and isinstance(payload["account"], dict):
        acc = payload["account"]
        print(f"- Account : {acc.get('name') or 'Apple ID'} <{acc.get('email') or 'unknown'}>")
        if acc.get("store_front"):
            print(f"- Store   : {acc['store_front']}  DSID: {acc.get('directory_services_id') or 'n/a'}")
    if payload.get("detail"):
        print(f"- Detail  : {redact_secrets(str(payload['detail']))}")


def print_ios_devices_human(devices: List[Dict[str, Any]]) -> None:
    """Render connected iOS/iPadOS devices detected via pymobiledevice3."""
    print("Connected iOS Devices (pymobiledevice3)\n")
    if not devices:
        print("No iOS devices detected via usbmuxd. Connect your iPhone/iPad via USB and unlock it.")
        return
    print(f"{'#':<4} {'Name':<24} {'Model':<16} {'iOS':<10} {'Conn':<8} {'UDID'}")
    print("-" * 100)
    for idx, dev in enumerate(devices, start=1):
        print(
            f"{idx:<4} {str(dev.get('name') or '')[:22]:<24} "
            f"{str(dev.get('product_type') or '')[:14]:<16} "
            f"{str(dev.get('ios_version') or '')[:8]:<10} "
            f"{str(dev.get('connection_type') or '')[:6]:<8} "
            f"{dev.get('udid') or ''}"
        )


def print_ios_install_human(install_res: Dict[str, Any]) -> None:
    """Render iOS pairing/installation result."""
    print("\niOS Device Installation Completed")
    print(f"- Device : {install_res.get('device_name') or install_res.get('device_udid')}")
    print(f"- UDID   : {install_res.get('device_udid')}")
    if install_res.get("ios_version"):
        print(f"- iOS    : {install_res['ios_version']}")
    if install_res.get("paired_during_install"):
        print("- Pairing: Newly paired during installation")
    print(f"- IPA    : {install_res.get('ipa_path')}")


def print_download_human(res: DownloadResult) -> None:
    """Render the standardized Download completed report."""
    total = sum(a.size_bytes for a in res.artifacts)
    v = res.verification
    ver_parts = ["download complete", "local SHA-256 computed"]
    if v.source_digest_verified:
        ver_parts.append("source digest verified")
    else:
        ver_parts.append("source digest NOT verified")
    if v.package_metadata_inspected:
        ver_parts.append("IPA metadata inspected" if res.engine == "ipatool" else "APK metadata inspected")
    if v.signature_inspected:
        ver_parts.append("FairPlay SC_Info inspected" if res.engine == "ipatool" else "signing cert inspected")

    print("Download completed\n")
    print(f"- Application: {res.application_name}")
    print(f"- Package ID: {res.package_id}")
    print(f"- Source: {res.source_name}")
    print(f"- Engine: {res.engine}")
    print(f"- Version: {res.version_name}")
    print(f"- Version code: {res.version_code}")
    arch_suffix = " (defaulted)" if res.architecture_defaulted else ""
    arch_label = "Platform" if res.engine == "ipatool" else "Architecture"
    print(f"- {arch_label}: {res.architecture}{arch_suffix}")
    print(f"- Packaging mode: {res.packaging_mode}")
    print("- Files downloaded:")
    for item in res.artifacts:
        tag = "repackaged" if item.repackaged else ("verified" if item.source_verified else "unverified-source")
        print(f"  - {item.relative_path} ({format_bytes(item.size_bytes)}, sha256={item.sha256[:12]}..., {tag})")
    print(f"- Total size: {format_bytes(total)}")
    print(f"- Verification status: {'; '.join(ver_parts)}")
    print(f"- Download location: {res.output_dir}")
    if res.manifest_path:
        print(f"- Manifest: {res.manifest_path}")
    if res.install_command:
        print(f"- ADB split install: {res.install_command}")
    for w in res.warnings:
        print(f"[WARN] {redact_secrets(w)}")
