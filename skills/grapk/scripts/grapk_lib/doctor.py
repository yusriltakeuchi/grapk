"""Self-diagnostics (`grapk.py doctor`) for Grapk runtime and engines."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .engines.apkeep import APKEEP_INSTALL_URL, ApkeepAdapter
from .engines.goopdl import GOOPDL_INSTALL_URL, GoopdlAdapter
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


def run_doctor(
    *,
    output_root: Optional[str] = None,
    goopdl: Optional[GoopdlAdapter] = None,
    apkeep: Optional[ApkeepAdapter] = None,
    runner: SubprocessRunner = run_subprocess,
) -> Dict[str, Any]:
    """Collect real environment, engine, permission, and optional tool diagnostics."""
    goopdl_adapter = goopdl or GoopdlAdapter(runner=runner)
    apkeep_adapter = apkeep or ApkeepAdapter(runner=runner)

    checks: List[Dict[str, Any]] = []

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
        checks.append(
            {
                "level": "OK" if (goopdl_ver and goopdl_help) else "WARN",
                "name": "goopdl version",
                "detail": f"{goopdl_ver or 'unknown'} (--help {'ok' if goopdl_help else 'failed'})",
                "action": None if goopdl_help else f"Reinstall or verify goopdl: {GOOPDL_INSTALL_URL}",
            }
        )
    else:
        checks.append(
            {
                "level": "FAIL",
                "name": "goopdl found",
                "detail": "not found on PATH",
                "action": f"Install goopdl manually from {GOOPDL_INSTALL_URL} (e.g., `uv tool install goopdl`).",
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
        checks.append(
            {
                "level": "OK" if (apkeep_ver and apkeep_help) else "WARN",
                "name": "apkeep version",
                "detail": (
                    f"{apkeep_ver or 'unknown'} "
                    f"(sources: {', '.join(apkeep_sources) or 'unknown'})"
                ),
                "action": None if apkeep_help else f"Verify apkeep installation: {APKEEP_INSTALL_URL}",
            }
        )
    else:
        checks.append(
            {
                "level": "FAIL",
                "name": "apkeep found",
                "detail": "not found on PATH",
                "action": f"Install apkeep manually from {APKEEP_INSTALL_URL} (e.g., `brew install apkeep` or `cargo install apkeep`).",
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

    apkeditor_bin = shutil.which("apkeditor") or shutil.which("APKEditor") or os.environ.get("GRAPK_APKEDITOR_JAR")
    java_bin = shutil.which("java")
    if apkeditor_bin:
        checks.append(
            {
                "level": "OK",
                "name": "Optional split-APK merger (APKEditor)",
                "detail": f"{apkeditor_bin} (java: {java_bin or 'not found'})",
                "action": None,
            }
        )
    else:
        checks.append(
            {
                "level": "INFO",
                "name": "Optional split-APK merger (APKEditor)",
                "detail": "not installed (--packaging bundle works without it; only --packaging merge requires APKEditor)",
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

    has_fail = any(c["level"] == "FAIL" for c in checks)
    return {
        "grapk_version": __version__,
        "healthy": not has_fail,
        "checks": checks,
        "engines": {
            "goopdl": {"available": bool(goopdl_bin), "version": goopdl_ver, "path": goopdl_bin},
            "apkeep": {
                "available": bool(apkeep_bin),
                "version": apkeep_ver,
                "path": apkeep_bin,
                "sources": list(apkeep_sources),
            },
        },
        "output_directory": str(resolved_out) if resolved_out else None,
        "android_tools": {k: bool(v) for k, v in android_tools.items()},
    }
