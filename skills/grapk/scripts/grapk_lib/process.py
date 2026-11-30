"""Safe subprocess execution, input validation, path sanitization, and redaction."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

from . import __version__
from .models import (
    APPLE_PLATFORMS,
    DEFAULT_APPLE_PLATFORM,
    DEFAULT_ARCH,
    GrapkSecurityError,
    GrapkTransientError,
    GrapkValidationError,
    ProcessOutput,
    VALID_GOOPDL_ARCHS,
)

SKILL_DIR = Path(__file__).resolve().parents[2]

PACKAGE_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")
APPLE_APP_ID_RE = re.compile(r"^\d{5,20}$")
VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+\-]{0,63}$")
COUNTRY_RE = re.compile(r"^[A-Za-z]{2}$")
PROXY_RE = re.compile(r"^(https?|socks5h?|socks4)://[^\s]+$", re.IGNORECASE)

_SECRET_PATTERNS = (
    (re.compile(r"ya29\.[A-Za-z0-9_\-\.]+"), "[REDACTED_AUTH_TOKEN]"),
    (re.compile(r"oauth2_4/[A-Za-z0-9_\-\.]+"), "[REDACTED_OAUTH_TOKEN]"),
    (re.compile(r"aas_et/[A-Za-z0-9_\-\.=]+"), "[REDACTED_AAS_TOKEN]"),
    (
        re.compile(
            r"(--(?:aas-token|auth-token|oauth-token|password|auth-code|keychain-passphrase|-t)\s+)([^\s'\"]+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    (
        re.compile(
            r"(\"(?:password|password_token|keychain_passphrase|auth_code)\"\s*:\s*\")([^\"]*)(\")",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]\3",
    ),
    (
        re.compile(
            r"((?:GOOPDL_AAS_TOKEN|GOOPDL_ACCOUNT_EMAIL|GRAPK_IPATOOL_KEYCHAIN_PASSPHRASE|aas_token|auth_token|password_token)\s*=\s*)([^\s\r\n]+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
)

_ADB_ABI_MAP: Dict[str, str] = {
    "arm64-v8a": "arm64",
    "armeabi-v7a": "armv7",
    "armeabi": "armv7",
    "x86": "x86",
    "x86_64": "x86_64",
}

SubprocessRunner = Callable[..., ProcessOutput]


def redact_secrets(text: str) -> str:
    """Scrub potential credentials and tokens from logs, errors, and manifests."""
    if not text:
        return text
    cleaned = text
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def validate_package_id(package_id: str) -> str:
    """Validate an Android application package ID."""
    candidate = (package_id or "").strip()
    if not candidate or len(candidate) > 255 or not PACKAGE_ID_RE.match(candidate):
        raise GrapkValidationError(
            f"Invalid Android package ID: {package_id!r}. "
            "Expected reverse-domain format such as 'com.spotify.music'.",
            hint="Provide a valid package ID (e.g., com.spotify.music) or search by name first.",
        )
    return candidate


def validate_version(version: str) -> str:
    """Validate an Android version code or version name string safely."""
    candidate = (version or "").strip()
    if (
        not candidate
        or ".." in candidate
        or "/" in candidate
        or "\\" in candidate
        or not VERSION_RE.match(candidate)
    ):
        raise GrapkValidationError(
            f"Invalid version identifier: {version!r}.",
            hint="Pass a numeric version code (e.g. 231205015) or clean version name (e.g. 1.19.0).",
        )
    return candidate


def validate_country(country: Optional[str]) -> Optional[str]:
    """Validate and uppercase a 2-letter ISO country code."""
    if country is None:
        return None
    candidate = country.strip()
    if not COUNTRY_RE.match(candidate):
        raise GrapkValidationError(
            f"Invalid country code: {country!r}. Expected a 2-letter ISO code such as US or ID."
        )
    return candidate.upper()


def validate_proxy_url(proxy: Optional[str]) -> Optional[str]:
    """Validate a proxy URL without allowing shell metacharacters or spaces."""
    if proxy is None:
        return None
    candidate = proxy.strip()
    if not PROXY_RE.match(candidate):
        raise GrapkValidationError(
            f"Invalid proxy URL: {proxy!r}. Expected http://, https://, or socks5://host:port."
        )
    return candidate


def validate_arch(arch: Optional[str]) -> str:
    """Validate target Android architecture identifier."""
    if arch is None:
        return DEFAULT_ARCH
    candidate = arch.strip().lower()
    if candidate not in VALID_GOOPDL_ARCHS:
        raise GrapkValidationError(
            f"Unsupported architecture: {arch!r}. "
            f"Choose from: {', '.join(VALID_GOOPDL_ARCHS)}, or 'auto' for connected ADB inspection."
        )
    return candidate


def validate_apple_platform(platform_name: Optional[str]) -> str:
    """Validate target Apple platform identifier for ipatool."""
    if platform_name is None:
        return DEFAULT_APPLE_PLATFORM
    candidate = platform_name.strip().lower()
    aliases = {"ios": "iphone", "ipados": "ipad", "tvos": "appletvos", "visionos": "xros"}
    candidate = aliases.get(candidate, candidate)
    if candidate not in APPLE_PLATFORMS:
        raise GrapkValidationError(
            f"Unsupported Apple platform: {platform_name!r}. "
            f"Choose from: {', '.join(APPLE_PLATFORMS)}."
        )
    return candidate


def validate_apple_app_id(app_id: str) -> str:
    """Validate a numeric Apple App Store track ID."""
    candidate = (app_id or "").strip()
    if not APPLE_APP_ID_RE.match(candidate):
        raise GrapkValidationError(
            f"Invalid Apple App Store ID: {app_id!r}. Expected a numeric track ID such as 6747055781."
        )
    return candidate


def default_download_root() -> Path:
    """Return the default user download directory ~/Downloads/Grapk."""
    return Path.home() / "Downloads" / "Grapk"


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def sanitize_output_dir(raw_path: Optional[str], *, skill_dir: Path = SKILL_DIR) -> Path:
    """Resolve and validate the output directory, blocking writes inside the skill dir."""
    if raw_path is None or not str(raw_path).strip():
        target = default_download_root()
    else:
        raw_str = str(raw_path).strip()
        if "\x00" in raw_str:
            raise GrapkSecurityError("Output path contains null bytes.")
        expanded = Path(raw_str).expanduser()
        target = expanded.resolve() if expanded.is_absolute() else (Path.cwd() / expanded).resolve()

    if _is_within(target, skill_dir):
        raise GrapkSecurityError(
            f"Refusing to save downloads inside the installed skill directory ({skill_dir}).",
            hint="Use the default ~/Downloads/Grapk directory or pass a separate --output path.",
        )

    if len(target.parts) <= 1:
        raise GrapkSecurityError(
            f"Refusing to use filesystem root {target} as download destination."
        )

    return target


def safe_subdir_name(value: str) -> str:
    """Convert an arbitrary version or label into a safe single directory component."""
    cleaned = re.sub(r"[^A-Za-z0-9._\-]+", "_", (value or "").strip())
    cleaned = cleaned.strip("._-")
    if not cleaned or cleaned in (".", ".."):
        return "unknown"
    return cleaned[:80]


def run_subprocess(
    argv: Sequence[str],
    *,
    cwd: Optional[Path] = None,
    timeout: int = 300,
    env: Optional[Dict[str, str]] = None,
) -> ProcessOutput:
    """Execute a command safely with shell=False and separate stdout/stderr capture."""
    cmd = [str(part) for part in argv]
    if not cmd:
        raise GrapkValidationError("Cannot execute an empty command.")

    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)

    try:
        completed = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=merged_env,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return ProcessOutput(
            argv=cmd,
            returncode=completed.returncode,
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
            timed_out=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        return ProcessOutput(
            argv=cmd,
            returncode=124,
            stdout=stdout,
            stderr=stderr or f"Command timed out after {timeout}s.",
            timed_out=True,
        )


def detect_adb_arch(runner: SubprocessRunner = run_subprocess) -> Tuple[Optional[str], str]:
    """Optionally inspect a single connected Android device's primary ABI via ADB."""
    adb_bin = shutil.which("adb")
    if not adb_bin:
        return None, "adb not found on PATH"

    devices_res = runner([adb_bin, "devices"], timeout=10)
    if devices_res.returncode != 0:
        return None, "adb devices failed"

    online_serials = []
    for line in devices_res.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            online_serials.append(parts[0])

    if not online_serials:
        return None, "no connected online ADB device"
    if len(online_serials) > 1:
        return None, f"multiple ADB devices connected ({len(online_serials)}); specify --arch explicitly"

    prop_res = runner(
        [adb_bin, "-s", online_serials[0], "shell", "getprop", "ro.product.cpu.abi"],
        timeout=10,
    )
    if prop_res.returncode != 0:
        return None, "failed to query ro.product.cpu.abi"

    abi = prop_res.stdout.strip()
    mapped = _ADB_ABI_MAP.get(abi)
    if not mapped:
        return None, f"unrecognized device ABI {abi!r}"
    return mapped, f"detected from ADB device ({abi} -> {mapped})"


def fetch_json(url: str, *, timeout: int = 15) -> Any:
    """Fetch JSON over HTTPS using Python's standard library."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"Grapk/{__version__} (+https://github.com/yusriltakeuchi/grapk)",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = resp.read().decode("utf-8", errors="replace")
            return json.loads(payload)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GrapkTransientError(
            f"Network error querying {url}: {exc}",
            hint="Check your internet connection and retry.",
        ) from exc
    except json.JSONDecodeError as exc:
        raise GrapkTransientError(f"Invalid JSON received from {url}: {exc}") from exc
