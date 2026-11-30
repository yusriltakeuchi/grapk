"""Self-diagnostics (`grapk.py doctor`) for Grapk runtime and engines."""

from __future__ import annotations

import importlib
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __author__, __repo_url__, __version__
from .engines.apkeep import APKEEP_INSTALL_URL, ApkeepAdapter
from .engines.goopdl import GOOPDL_INSTALL_URL, GoopdlAdapter
from .engines.grapk import GrapkAdapter
from .engines.ios_device import IosDeviceAdapter, PYMOBILEDEVICE3_URL
from .engines.ipatool import IPATOOL_INSTALL_URL, IpatoolAdapter
from .installer import (
    LOCKED_APKEDITOR_VERSION,
    LOCKED_APKEEP_VERSION,
    LOCKED_GOOPDL_VERSION,
    LOCKED_IPATOOL_VERSION,
    LOCKED_PYFIGLET_VERSION,
    LOCKED_PYMOBILEDEVICE3_VERSION,
    LOCKED_TOOL_VERSIONS,
    find_managed_pyfiglet_dir,
    find_managed_tool,
    get_tools_root,
    install_tools,
)
from .process import SubprocessRunner, run_subprocess, sanitize_output_dir
from .verifier import find_android_tool


def _is_dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".grapk_write_test_", dir=str(path))
        os.close(fd)
        Path(tmp).unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _version_matches_locked(detected: Optional[str], locked: str) -> bool:
    if not detected:
        return False
    clean = detected.strip()
    return clean == locked or clean.startswith(f"{locked}.") or clean.startswith(f"{locked}-") or clean.startswith(f"{locked}+")


def run_doctor(
    *,
    output_root: Optional[str] = None,
    goopdl: Optional[GoopdlAdapter] = None,
    apkeep: Optional[ApkeepAdapter] = None,
    grapk_engine: Optional[GrapkAdapter] = None,
    ipatool: Optional[IpatoolAdapter] = None,
    ios_device: Optional[IosDeviceAdapter] = None,
    runner: SubprocessRunner = run_subprocess,
    auto_install: bool = False,
    allow_brew_fallback: bool = False,
) -> Dict[str, Any]:
    """Collect real environment, engine, permission, and optional tool diagnostics."""
    goopdl_adapter = goopdl or GoopdlAdapter(runner=runner)
    apkeep_adapter = apkeep or ApkeepAdapter(runner=runner)
    grapk_adapter = grapk_engine or GrapkAdapter()
    ipatool_adapter = ipatool or IpatoolAdapter(runner=runner)
    ios_adapter = ios_device or IosDeviceAdapter(runner=runner)

    install_report: Optional[Dict[str, Any]] = None
    if auto_install:
        missing_targets: List[str] = []
        if not goopdl_adapter.detect_binary():
            missing_targets.append("goopdl")
        if not apkeep_adapter.detect_binary():
            missing_targets.append("apkeep")
        has_apkeditor = bool(
            shutil.which("apkeditor")
            or shutil.which("APKEditor")
            or os.environ.get("GRAPK_APKEDITOR_JAR")
            or find_managed_tool("apkeditor")
        )
        if not has_apkeditor:
            missing_targets.append("apkeditor")
        if not ipatool_adapter.detect_binary():
            missing_targets.append("ipatool")
        if not ios_adapter.detect_binary():
            missing_targets.append("pymobiledevice3")
        if missing_targets:
            install_report = install_tools(
                missing_targets,
                allow_brew_fallback=allow_brew_fallback,
                runner=runner,
            )

    checks: List[Dict[str, Any]] = []

    if install_report is not None:
        for item in install_report.get("items", []):
            if item.get("status") == "succeeded":
                checks.append(
                    {
                        "level": "OK",
                        "name": f"Auto-installed {item['tool']}",
                        "detail": f"{item.get('detected_version') or item['version']} -> {item['path']}",
                        "action": None if item.get("version_locked", True) else (item.get("warnings") or [None])[0],
                    }
                )
            else:
                checks.append(
                    {
                        "level": "WARN",
                        "name": f"Auto-install {item['tool']} failed",
                        "detail": item.get("error") or "unknown error",
                        "action": item.get("hint"),
                    }
                )

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 9)
    checks.append(
        {
            "level": "OK" if py_ok else "FAIL",
            "name": "Python runtime",
            "detail": f"Python {py_ver}",
            "action": None if py_ok else "Upgrade to Python 3.9 or newer.",
        }
    )

    goopdl_bin = goopdl_adapter.detect_binary()
    goopdl_ver = goopdl_adapter.get_version() if goopdl_bin else None
    goopdl_help = goopdl_adapter.check_help() if goopdl_bin else False
    if goopdl_bin:
        checks.append(
            {
                "level": "OK",
                "name": "goopdl found",
                "detail": goopdl_bin,
                "action": None,
            }
        )
        goopdl_locked_ok = _version_matches_locked(goopdl_ver, LOCKED_GOOPDL_VERSION)
        goopdl_ver_action = None
        if not goopdl_help:
            goopdl_ver_action = f"Reinstall or verify goopdl: {GOOPDL_INSTALL_URL}"
        elif goopdl_ver and not goopdl_locked_ok:
            goopdl_ver_action = (
                f"Detected goopdl {goopdl_ver}, expected locked {LOCKED_GOOPDL_VERSION}. "
                "Run `grapk.py install goopdl --force` and pass `--prefer-managed` to avoid breaking changes."
            )
        checks.append(
            {
                "level": "OK" if (goopdl_ver and goopdl_help and goopdl_locked_ok) else "WARN",
                "name": "goopdl version",
                "detail": (
                    f"{goopdl_ver or 'unknown'} "
                    f"(locked: {LOCKED_GOOPDL_VERSION}; --help {'ok' if goopdl_help else 'failed'})"
                ),
                "action": goopdl_ver_action,
            }
        )
    else:
        checks.append(
            {
                "level": "FAIL",
                "name": "goopdl found",
                "detail": "not found on PATH or managed tools directory",
                "action": f"Run `grapk.py install goopdl` (locked {LOCKED_GOOPDL_VERSION}) or install from {GOOPDL_INSTALL_URL}.",
            }
        )

    apkeep_bin = apkeep_adapter.detect_binary()
    apkeep_ver = apkeep_adapter.get_version() if apkeep_bin else None
    apkeep_help = apkeep_adapter.check_help() if apkeep_bin else False
    apkeep_sources = apkeep_adapter.discover_sources() if apkeep_bin else ()
    if apkeep_bin:
        checks.append(
            {
                "level": "OK",
                "name": "apkeep found",
                "detail": apkeep_bin,
                "action": None,
            }
        )
        apkeep_locked_ok = _version_matches_locked(apkeep_ver, LOCKED_APKEEP_VERSION)
        apkeep_ver_action = None
        if not apkeep_help:
            apkeep_ver_action = f"Verify apkeep installation: {APKEEP_INSTALL_URL}"
        elif apkeep_ver and not apkeep_locked_ok:
            apkeep_ver_action = (
                f"Detected apkeep {apkeep_ver}, expected locked {LOCKED_APKEEP_VERSION} "
                "(apkeep >= 1.1.0 removed Huawei AppGallery support). "
                "Run `grapk.py install apkeep --force` and pass `--prefer-managed` if needed."
            )
        checks.append(
            {
                "level": "OK" if (apkeep_ver and apkeep_help and apkeep_locked_ok) else "WARN",
                "name": "apkeep version",
                "detail": (
                    f"{apkeep_ver or 'unknown'} "
                    f"(locked: {LOCKED_APKEEP_VERSION}; sources: {', '.join(apkeep_sources) or 'unknown'})"
                ),
                "action": apkeep_ver_action,
            }
        )
    else:
        checks.append(
            {
                "level": "FAIL",
                "name": "apkeep found",
                "detail": "not found on PATH or managed tools directory",
                "action": f"Run `grapk.py install apkeep` (locked {LOCKED_APKEEP_VERSION}) or install from {APKEEP_INSTALL_URL}.",
            }
        )

    cwd_writable = os.access(Path.cwd(), os.W_OK)
    checks.append(
        {
            "level": "OK" if cwd_writable else "WARN",
            "name": "Working directory permissions",
            "detail": f"{Path.cwd()} ({'writable' if cwd_writable else 'read-only'})",
            "action": None if cwd_writable else "Run from a writable directory or pass --output explicitly.",
        }
    )

    try:
        resolved_out = sanitize_output_dir(output_root)
        out_writable = _is_dir_writable(resolved_out)
        checks.append(
            {
                "level": "OK" if out_writable else "FAIL",
                "name": "Output directory writable",
                "detail": str(resolved_out),
                "action": (
                    None
                    if out_writable
                    else (
                        f"Check permissions on {resolved_out} (if running inside a sandbox, "
                        "pass --output ./downloads or approve outside-sandbox execution)."
                    )
                ),
            }
        )
    except Exception as exc:
        resolved_out = None
        checks.append(
            {
                "level": "FAIL",
                "name": "Output directory writable",
                "detail": str(exc),
                "action": "Pass a valid --output path outside the skill directory.",
            }
        )

    android_tools = {
        name: find_android_tool(name)
        for name in ("adb", "aapt2", "aapt", "apksigner", "apkanalyzer")
    }
    found_android = [k for k, v in android_tools.items() if v]
    if found_android:
        checks.append(
            {
                "level": "OK",
                "name": "Android inspection utilities",
                "detail": f"available: {', '.join(found_android)}",
                "action": None,
            }
        )
    else:
        checks.append(
            {
                "level": "WARN",
                "name": "Android inspection tools unavailable",
                "detail": "optional adb/aapt2/apksigner/apkanalyzer not found",
                "action": "Not required for downloading APKs. Install Android SDK build-tools/platform-tools only if deep APK/certificate inspection is needed.",
            }
        )

    apkeditor_bin = (
        shutil.which("apkeditor")
        or shutil.which("APKEditor")
        or os.environ.get("GRAPK_APKEDITOR_JAR")
        or find_managed_tool("apkeditor")
    )
    java_bin = shutil.which("java")
    if apkeditor_bin:
        checks.append(
            {
                "level": "OK" if (java_bin or not str(apkeditor_bin).endswith(".jar")) else "WARN",
                "name": "Optional split-APK merger (APKEditor)",
                "detail": f"{apkeditor_bin} (locked: {LOCKED_APKEDITOR_VERSION}; java: {java_bin or 'not found'})",
                "action": (
                    None
                    if (java_bin or not str(apkeditor_bin).endswith(".jar"))
                    else "Install Java (JDK/JRE 11+) before using `--packaging merge`."
                ),
            }
        )
    else:
        checks.append(
            {
                "level": "INFO",
                "name": "Optional split-APK merger (APKEditor)",
                "detail": (
                    f"not installed (locked: {LOCKED_APKEDITOR_VERSION}; --packaging bundle works without it; "
                    "--packaging merge auto-installs it)"
                ),
                "action": "Run `grapk.py install apkeditor` to pre-install it.",
            }
        )

    pyfiglet_ver: Optional[str] = None
    pyfiglet_source: Optional[str] = None
    try:
        pyf = importlib.import_module("pyfiglet")
        pyfiglet_ver = str(getattr(pyf, "__version__", LOCKED_PYFIGLET_VERSION))
        pyfiglet_source = "python-env"
    except ImportError:
        managed_pyf = find_managed_pyfiglet_dir()
        if managed_pyf is not None:
            pyfiglet_ver = LOCKED_PYFIGLET_VERSION
            pyfiglet_source = str(managed_pyf)

    if pyfiglet_ver:
        checks.append(
            {
                "level": "OK",
                "name": "PyFiglet banner renderer",
                "detail": f"pyfiglet {pyfiglet_ver} (locked: {LOCKED_PYFIGLET_VERSION}; source: {pyfiglet_source})",
                "action": None,
            }
        )
    else:
        checks.append(
            {
                "level": "INFO",
                "name": "PyFiglet banner renderer",
                "detail": f"not cached yet (locked: {LOCKED_PYFIGLET_VERSION}; auto-installs on `grapk.py banner`)",
                "action": "Run `grapk.py banner` to cache PyFiglet locally.",
            }
        )

    grapk_sources = grapk_adapter.supported_sources()
    checks.append(
        {
            "level": "OK",
            "name": "Grapk custom adapter",
            "detail": f"built-in (sources: {', '.join(grapk_sources) or 'none'})",
            "action": None,
        }
    )

    auth = goopdl_adapter.auth_status()
    checks.append(
        {
            "level": "INFO",
            "name": "Google Play authentication",
            "detail": auth.get("mode", "unknown"),
            "action": None,
        }
    )

    ipatool_bin = ipatool_adapter.detect_binary()
    ipatool_ver = ipatool_adapter.get_version() if ipatool_bin else None
    ipatool_auth = ipatool_adapter.auth_status() if ipatool_bin else {"logged_in": False, "mode": "unavailable"}
    if ipatool_bin:
        ipa_locked_ok = _version_matches_locked(ipatool_ver, LOCKED_IPATOOL_VERSION)
        checks.append(
            {
                "level": "OK" if ipa_locked_ok else "WARN",
                "name": "Apple App Store engine (ipatool)",
                "detail": f"{ipatool_bin} (version: {ipatool_ver or 'unknown'}; locked: {LOCKED_IPATOOL_VERSION})",
                "action": (
                    None
                    if ipa_locked_ok
                    else f"Run `grapk.py install ipatool --force` for locked {LOCKED_IPATOOL_VERSION}."
                ),
            }
        )
        checks.append(
            {
                "level": "OK" if ipatool_auth.get("logged_in") else "INFO",
                "name": "Apple App Store authentication",
                "detail": (
                    f"logged in ({ipatool_auth.get('email') or 'keychain'})"
                    if ipatool_auth.get("logged_in")
                    else "not logged in"
                ),
                "action": (
                    None
                    if ipatool_auth.get("logged_in")
                    else "Run `grapk.py auth login --email <apple-id>` before downloading iOS IPAs."
                ),
            }
        )
    else:
        checks.append(
            {
                "level": "INFO",
                "name": "Optional Apple App Store engine (ipatool)",
                "detail": f"not installed (locked: {LOCKED_IPATOOL_VERSION}; required only for `--source app-store` .ipa downloads)",
                "action": f"Run `grapk.py install ipatool` or install from {IPATOOL_INSTALL_URL}.",
            }
        )

    pm3_bin = ios_adapter.detect_binary()
    pm3_ver = ios_adapter.get_version() if pm3_bin else None
    if pm3_bin:
        pm3_locked_ok = _version_matches_locked(pm3_ver, LOCKED_PYMOBILEDEVICE3_VERSION)
        checks.append(
            {
                "level": "OK" if pm3_locked_ok else "WARN",
                "name": "Optional iOS device installer (pymobiledevice3)",
                "detail": f"{pm3_bin} (version: {pm3_ver or 'unknown'}; locked: {LOCKED_PYMOBILEDEVICE3_VERSION})",
                "action": (
                    None
                    if pm3_locked_ok
                    else f"Run `grapk.py install pymobiledevice3 --force` for locked {LOCKED_PYMOBILEDEVICE3_VERSION}."
                ),
            }
        )
    else:
        checks.append(
            {
                "level": "INFO",
                "name": "Optional iOS device installer (pymobiledevice3)",
                "detail": f"not installed (locked: {LOCKED_PYMOBILEDEVICE3_VERSION}; used by `grapk.py ios` for iPhone pairing and .ipa install)",
                "action": f"Run `grapk.py install pymobiledevice3` or install from {PYMOBILEDEVICE3_URL}.",
            }
        )

    try:
        tools_dir = str(get_tools_root())
    except Exception:
        tools_dir = None

    has_fail = any(c["level"] == "FAIL" for c in checks)
    return {
        "grapk_version": __version__,
        "author": __author__,
        "repo_url": __repo_url__,
        "healthy": not has_fail,
        "checks": checks,
        "locked_versions": {**LOCKED_TOOL_VERSIONS, "pyfiglet": LOCKED_PYFIGLET_VERSION},
        "tools_directory": tools_dir,
        "engines": {
            "goopdl": {"available": bool(goopdl_bin), "version": goopdl_ver, "locked_version": LOCKED_GOOPDL_VERSION, "path": goopdl_bin},
            "apkeep": {
                "available": bool(apkeep_bin),
                "version": apkeep_ver,
                "locked_version": LOCKED_APKEEP_VERSION,
                "path": apkeep_bin,
                "sources": list(apkeep_sources),
            },
            "grapk": {
                "available": True,
                "sources": list(grapk_sources),
            },
            "ipatool": {
                "available": bool(ipatool_bin),
                "version": ipatool_ver,
                "locked_version": LOCKED_IPATOOL_VERSION,
                "path": ipatool_bin,
                "logged_in": bool(ipatool_auth.get("logged_in")),
            },
            "pymobiledevice3": {
                "available": bool(pm3_bin),
                "version": pm3_ver,
                "locked_version": LOCKED_PYMOBILEDEVICE3_VERSION,
                "path": pm3_bin,
            },
            "apkeditor": {
                "available": bool(apkeditor_bin),
                "locked_version": LOCKED_APKEDITOR_VERSION,
                "path": apkeditor_bin,
                "java_available": bool(java_bin),
            },
            "pyfiglet": {
                "available": bool(pyfiglet_ver),
                "version": pyfiglet_ver,
                "locked_version": LOCKED_PYFIGLET_VERSION,
                "source": pyfiglet_source,
            },
        },
        "output_directory": str(resolved_out) if resolved_out else None,
        "android_tools": {k: bool(v) for k, v in android_tools.items()},
    }
