"""Adapter for the goopdl Google Play CLI engine."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..installer import (
    LOCKED_GOOPDL_VERSION,
    ensure_tool_installed,
    find_managed_tool,
    prefer_managed_tools,
)
from ..models import (
    GrapkAuthError,
    GrapkDependencyError,
    GrapkExecutionError,
    GrapkIntegrityError,
    GrapkNotFoundError,
    GrapkRateLimitError,
    GrapkTransientError,
    GrapkValidationError,
    ProcessOutput,
)
from ..process import (
    SubprocessRunner,
    redact_secrets,
    run_subprocess,
    validate_arch,
    validate_country,
    validate_package_id,
    validate_proxy_url,
    validate_version,
)

GOOPDL_INSTALL_URL = "https://villoh.github.io/goopdl/docs/installation/"

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_VERSION_RE = re.compile(r"goopdl\s+([0-9]+(?:\.[0-9]+)*[^\s]*)", re.IGNORECASE)
_LATEST_SUMMARY_RE = re.compile(r"Latest:\s*([^\s(]+)\s*\((\d+)\)")
_ADB_CMD_RE = re.compile(r"(adb\s+install-multiple\s+.+)")


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text or "")


def _extract_json_object(clean_text: str) -> Optional[Dict[str, Any]]:
    """Extract the first JSON object even if goopdl printed pool/auth lines before it."""
    start = clean_text.find("{")
    if start == -1:
        return None
    try:
        parsed, _ = json.JSONDecoder().raw_decode(clean_text, start)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _split_rich_row(line: str) -> List[str]:
    stripped = line.strip()
    if not (stripped.startswith("│") and stripped.endswith("│")):
        return []
    return [cell.strip() for cell in stripped.strip("│").split("│")]


class GoopdlAdapter:
    """Wrapper around the native goopdl executable."""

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
        """Locate the goopdl executable via override, PATH, or managed locked cache."""
        if self._explicit_binary:
            return self._explicit_binary
        managed = find_managed_tool("goopdl")
        if prefer_managed_tools(self._prefer_managed) and managed:
            return managed
        found = shutil.which("goopdl")
        if found:
            return found
        return managed

    def require_binary(self) -> str:
        """Return the goopdl executable path, auto-installing locked version if enabled."""
        exe = self.detect_binary()
        if not exe and self._auto_install:
            exe = ensure_tool_installed(
                "goopdl",
                prefer_managed=prefer_managed_tools(self._prefer_managed),
                runner=self._runner,
            )
        if not exe:
            raise GrapkDependencyError(
                "goopdl executable was not found on PATH.",
                hint=(
                    f"Run `grapk.py install goopdl` to install locked goopdl {LOCKED_GOOPDL_VERSION}, "
                    f"or install manually from {GOOPDL_INSTALL_URL}."
                ),
            )
        return exe

    def get_version(self) -> Optional[str]:
        """Return installed goopdl version string if available."""
        exe = self.detect_binary()
        if not exe:
            return None
        res = self._runner([exe, "--version"], timeout=15)
        if res.returncode != 0:
            return None
        clean = _strip_ansi(res.stdout + "\n" + res.stderr)
        match = _VERSION_RE.search(clean)
        return match.group(1) if match else clean.strip().splitlines()[0][:64]

    def check_help(self) -> bool:
        """Verify that `goopdl --help` executes cleanly."""
        exe = self.detect_binary()
        if not exe:
            return False
        res = self._runner([exe, "--help"], timeout=15)
        return res.returncode == 0

    def auth_status(self) -> Dict[str, Any]:
        """Inspect goopdl authentication mode without exposing credentials."""
        exe = self.detect_binary()
        if not exe:
            return {"available": False, "mode": "unavailable", "detail": "goopdl not installed"}
        res = self._runner([exe, "auth", "status"], timeout=15)
        clean = redact_secrets(_strip_ansi(res.stdout + "\n" + res.stderr))
        mode = "unknown"
        storage = None
        account_configured = False
        for line in clean.splitlines():
            if ":" not in line:
                continue
            key, val = [part.strip() for part in line.split(":", 1)]
            key_low = key.lower()
            if key_low == "mode":
                mode = val
            elif key_low == "account":
                account_configured = bool(val)
            elif key_low == "storage":
                storage = val
        return {
            "available": res.returncode == 0,
            "mode": mode,
            "account_configured": account_configured,
            "storage": storage,
            "exit_code": res.returncode,
        }

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        arch: str = "arm64",
        country: Optional[str] = None,
        proxy: Optional[str] = None,
        profile: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Search Google Play via `goopdl search`."""
        exe = self.require_binary()
        clean_query = (query or "").strip()
        if not clean_query:
            raise GrapkValidationError("Search query cannot be empty.")
        arch_val = validate_arch(arch)
        country_val = validate_country(country)
        proxy_val = validate_proxy_url(proxy)

        argv = [exe, "search", clean_query, "--limit", str(max(1, min(limit, 50))), "--arch", arch_val]
        if country_val:
            argv.extend(["--country", country_val])
        if proxy_val:
            argv.extend(["--proxy", proxy_val])
        if profile:
            argv.extend(["--profile", profile])

        res = self._runner(argv, timeout=60)
        if res.returncode != 0:
            raise self._map_error(res, "search")

        clean = _strip_ansi(res.stdout)
        if "No results found" in clean:
            return []

        results: List[Dict[str, Any]] = []
        for line in clean.splitlines():
            cols = _split_rich_row(line)
            if len(cols) >= 3 and cols[0].isdigit():
                pkg = cols[2]
                results.append(
                    {
                        "rank": int(cols[0]),
                        "title": cols[1],
                        "package_id": pkg,
                        "store_url": f"https://play.google.com/store/apps/details?id={pkg}",
                    }
                )
        return results

    def info(
        self,
        package_id: str,
        *,
        arch: str = "arm64",
        country: Optional[str] = None,
        proxy: Optional[str] = None,
        profile: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Inspect Google Play metadata using `goopdl info --raw` with table fallback."""
        exe = self.require_binary()
        pkg = validate_package_id(package_id)
        arch_val = validate_arch(arch)
        country_val = validate_country(country)
        proxy_val = validate_proxy_url(proxy)

        argv = [exe, "info", pkg, "--raw", "--arch", arch_val]
        if country_val:
            argv.extend(["--country", country_val])
        if proxy_val:
            argv.extend(["--proxy", proxy_val])
        if profile:
            argv.extend(["--profile", profile])

        res = self._runner(argv, timeout=60)
        if res.returncode != 0:
            raise self._map_error(res, f"info {pkg}")

        clean = _strip_ansi(res.stdout).strip()
        raw = _extract_json_object(clean)
        if raw is not None:
            if not raw:
                raise GrapkNotFoundError(
                    f"Application '{pkg}' was not found on Google Play.",
                    hint="Verify the exact package ID or search by application name first.",
                )
            return self._normalize_raw_info(pkg, raw)
        return self._parse_table_info(pkg, clean)

    def _normalize_raw_info(self, package_id: str, raw: Dict[str, Any]) -> Dict[str, Any]:
        details = raw.get("details") if isinstance(raw.get("details"), dict) else {}
        app_details = details.get("appDetails") if isinstance(details.get("appDetails"), dict) else {}
        rating_obj = raw.get("aggregateRating") if isinstance(raw.get("aggregateRating"), dict) else {}

        # Support both goopdl 2.x parse_app_item flat keys and nested DocV2 payloads.
        star_rating = (
            raw.get("rating_display")
            or raw.get("rating")
            or rating_obj.get("starRating")
        )
        if isinstance(star_rating, float):
            rating_str = f"{star_rating:.2f}"
        elif star_rating is not None:
            rating_str = str(star_rating)
        else:
            rating_str = None

        vc = app_details.get("versionCode") or raw.get("version_code")
        version_name = app_details.get("versionString") or raw.get("version")
        downloads = (
            app_details.get("numDownloads")
            or raw.get("downloads_bucket")
            or raw.get("total_downloads")
        )
        return {
            "package_id": raw.get("package_name") or raw.get("docid") or app_details.get("packageName") or package_id,
            "name": raw.get("title") or package_id,
            "developer": raw.get("developer") or raw.get("creator") or app_details.get("developerName"),
            "version_name": str(version_name) if version_name is not None else None,
            "version_code": str(vc) if vc is not None else None,
            "rating": rating_str,
            "downloads": str(downloads) if downloads is not None else None,
            "store_url": (
                raw.get("url")
                or raw.get("shareUrl")
                or f"https://play.google.com/store/apps/details?id={package_id}"
            ),
        }

    def _parse_table_info(self, package_id: str, clean_stdout: str) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "package_id": package_id,
            "name": package_id,
            "developer": None,
            "version_name": None,
            "version_code": None,
            "rating": None,
            "downloads": None,
            "store_url": f"https://play.google.com/store/apps/details?id={package_id}",
        }
        for line in clean_stdout.splitlines():
            cols = _split_rich_row(line)
            if len(cols) != 2:
                continue
            field_name, value = cols[0].lower(), cols[1]
            if field_name == "package":
                data["package_id"] = value
            elif field_name == "version":
                m = re.match(r"^([^\s(]+)\s*\((\d+)\)$", value)
                if m:
                    data["version_name"] = m.group(1)
                    data["version_code"] = m.group(2)
                else:
                    data["version_name"] = value
            elif field_name == "developer":
                data["developer"] = None if value == "N/A" else value
            elif field_name == "rating":
                data["rating"] = None if value == "N/A" else value
            elif field_name == "downloads":
                data["downloads"] = None if value == "N/A" else value
            elif field_name == "play store":
                data["store_url"] = value
        return data

    def latest(
        self,
        package_id: str,
        *,
        arch: str = "arm64",
        country: Optional[str] = None,
        stable: int = 3,
        proxy: Optional[str] = None,
        profile: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Find newest rollout version using `goopdl latest`."""
        exe = self.require_binary()
        pkg = validate_package_id(package_id)
        arch_val = validate_arch(arch)
        country_val = validate_country(country)
        proxy_val = validate_proxy_url(proxy)

        argv = [exe, "latest", pkg, "--arch", arch_val, "--stable", str(max(1, stable))]
        if country_val:
            argv.extend(["--country", country_val])
        if proxy_val:
            argv.extend(["--proxy", proxy_val])
        if profile:
            argv.extend(["--profile", profile])

        res = self._runner(argv, timeout=180)
        if res.returncode != 0:
            raise self._map_error(res, f"latest {pkg}")

        clean = _strip_ansi(res.stdout)
        probes: List[Dict[str, Any]] = []
        for line in clean.splitlines():
            cols = _split_rich_row(line)
            if len(cols) == 3 and cols[2].isdigit():
                probes.append(
                    {
                        "gsf_prefix": cols[0],
                        "version_name": cols[1],
                        "version_code": int(cols[2]),
                    }
                )

        latest_name = None
        latest_code = None
        match = _LATEST_SUMMARY_RE.search(clean)
        if match:
            latest_name = match.group(1)
            latest_code = int(match.group(2))
        elif probes:
            top = max(probes, key=lambda p: p["version_code"])
            latest_name = top["version_name"]
            latest_code = top["version_code"]

        return {
            "package_id": pkg,
            "latest_version_name": latest_name,
            "latest_version_code": latest_code,
            "probes": probes,
            "discovery_method": "goopdl multi-profile GSF pool probing",
        }

    def list_splits(self, package_id: str, *, arch: str = "arm64") -> List[str]:
        """List available split APKs using `goopdl list-splits`."""
        exe = self.require_binary()
        pkg = validate_package_id(package_id)
        arch_val = validate_arch(arch)
        res = self._runner([exe, "list-splits", pkg, "--arch", arch_val], timeout=60)
        if res.returncode != 0:
            raise self._map_error(res, f"list-splits {pkg}")

        clean = _strip_ansi(res.stdout)
        if "has no split APKs" in clean:
            return []

        splits: List[str] = []
        for line in clean.splitlines():
            cols = _split_rich_row(line)
            if len(cols) >= 2 and cols[0].isdigit():
                splits.append(cols[1])
        return splits

    def inspect_delivery(
        self,
        package_id: str,
        *,
        version_code: int,
        arch: str = "arm64",
        country: Optional[str] = None,
        proxy: Optional[str] = None,
        profile: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Inspect delivery splits and ABI compatibility without downloading."""
        exe = self.require_binary()
        pkg = validate_package_id(package_id)
        arch_val = validate_arch(arch)
        country_val = validate_country(country)
        proxy_val = validate_proxy_url(proxy)

        argv = [
            exe,
            "inspect-delivery",
            pkg,
            "--version",
            str(int(version_code)),
            "--arch",
            arch_val,
            "--json",
        ]
        if country_val:
            argv.extend(["--country", country_val])
        if proxy_val:
            argv.extend(["--proxy", proxy_val])
        if profile:
            argv.extend(["--profile", profile])

        res = self._runner(argv, timeout=60)
        if res.returncode != 0:
            raise self._map_error(res, f"inspect-delivery {pkg}")

        clean = _strip_ansi(res.stdout).strip()
        parsed = _extract_json_object(clean)
        if parsed is None:
            raise GrapkExecutionError(
                "goopdl inspect-delivery returned non-JSON output."
            )
        return parsed

    def build_download_argv(
        self,
        package_id: str,
        *,
        output_dir: Path,
        arch: str = "arm64",
        version: Optional[str] = None,
        splits: bool = True,
        extras: bool = False,
        locale: Optional[str] = None,
        dm: bool = False,
        country: Optional[str] = None,
        proxy: Optional[str] = None,
        profile: Optional[str] = None,
        integrity_manifest_path: Optional[Path] = None,
        fast: bool = False,
    ) -> List[str]:
        """Build the exact argv array for `goopdl download` or `goopdl fast-download`."""
        exe = self.require_binary()
        pkg = validate_package_id(package_id)
        arch_val = validate_arch(arch)
        country_val = validate_country(country)
        proxy_val = validate_proxy_url(proxy)

        if fast:
            if version:
                raise GrapkValidationError(
                    "goopdl fast-download only fetches the latest version and does not accept --version.",
                    hint="Omit --fast when downloading a specific version.",
                )
            if locale or dm:
                raise GrapkValidationError(
                    "goopdl fast-download does not support --locale or --dm.",
                    hint="Omit --fast to use full goopdl download options.",
                )
            argv = [
                exe,
                "fast-download",
                pkg,
                "-o",
                str(output_dir),
                "-a",
                arch_val,
                "--splits" if splits else "--no-splits",
                "--extras" if extras else "--no-extras",
            ]
        else:
            argv = [
                exe,
                "download",
                pkg,
                "-o",
                str(output_dir),
                "-a",
                arch_val,
                "--splits" if splits else "--no-splits",
                "--extras" if extras else "--no-extras",
            ]
            if version:
                argv.extend(["-v", validate_version(version)])
            if locale:
                if not splits:
                    raise GrapkValidationError("--locale requires split APKs to be enabled.")
                argv.extend(["-l", locale.strip()])
            if dm:
                argv.append("--dm")
            if integrity_manifest_path:
                argv.extend(["--integrity-manifest", str(integrity_manifest_path)])

        if country_val:
            argv.extend(["-c", country_val])
        if proxy_val:
            argv.extend(["-p", proxy_val])
        if profile:
            argv.extend(["--profile", profile])
        return argv

    def download(
        self,
        package_id: str,
        *,
        output_dir: Path,
        arch: str = "arm64",
        version: Optional[str] = None,
        splits: bool = True,
        extras: bool = False,
        locale: Optional[str] = None,
        dm: bool = False,
        country: Optional[str] = None,
        proxy: Optional[str] = None,
        profile: Optional[str] = None,
        integrity_manifest_path: Optional[Path] = None,
        fast: bool = False,
        timeout: int = 900,
    ) -> Dict[str, Any]:
        """Execute a goopdl download and return parsed output metadata."""
        argv = self.build_download_argv(
            package_id,
            output_dir=output_dir,
            arch=arch,
            version=version,
            splits=splits,
            extras=extras,
            locale=locale,
            dm=dm,
            country=country,
            proxy=proxy,
            profile=profile,
            integrity_manifest_path=integrity_manifest_path,
            fast=fast,
        )
        res = self._runner(argv, timeout=timeout)
        if res.returncode != 0:
            raise self._map_error(res, f"download {package_id}")

        clean_out = redact_secrets(_strip_ansi(res.stdout))
        clean_err = redact_secrets(_strip_ansi(res.stderr))
        adb_match = _ADB_CMD_RE.search(clean_out)

        return {
            "argv": argv,
            "stdout": clean_out,
            "stderr": clean_err,
            "adb_install_hint": adb_match.group(1).strip() if adb_match else None,
        }

    def _map_error(self, res: ProcessOutput, action: str) -> Exception:
        combined = redact_secrets(_strip_ansi(res.stderr + "\n" + res.stdout)).strip()
        low = combined.lower()

        if res.timed_out:
            return GrapkTransientError(
                f"goopdl timed out during {action}.",
                hint="Retry later or check network connectivity.",
            )
        if res.returncode == 2:
            return GrapkValidationError(
                f"goopdl rejected input or configuration during {action}: {combined or 'exit code 2'}",
                hint="Check package ID, architecture, version format, or environment credentials.",
            )
        if res.returncode == 3:
            if "pool is busy" in low or "holds the lock" in low:
                return GrapkAuthError(
                    "goopdl token pool is busy (another goopdl process holds the lock).",
                    hint="Wait for the active goopdl process to finish before retrying.",
                )
            return GrapkAuthError(
                f"goopdl authentication failed during {action}: {combined or 'exit code 3'}",
                hint="Run `grapk.py doctor` to verify auth mode. Anonymous mode depends on the Aurora token dispenser.",
            )
        if res.returncode == 4:
            return GrapkNotFoundError(
                f"Requested application or version is unavailable on Google Play: {combined or 'exit code 4'}",
                hint="Verify the package ID or inspect available versions.",
            )
        if res.returncode == 5 or "429" in low or "rate limit" in low:
            return GrapkRateLimitError(
                f"Google Play or token dispenser rate-limited the request during {action}.",
                hint="Wait before retrying; avoid repeated concurrent dispenser requests.",
            )
        if "integrity" in low or "digest" in low or "checksum" in low:
            return GrapkIntegrityError(
                f"goopdl integrity verification failed during {action}: {combined}",
                hint="Do not trust incomplete or mismatched artifacts; retry cleanly.",
            )
        if any(tok in low for tok in ("network", "connection", "timeout", "temporarily", "502", "503")):
            return GrapkTransientError(
                f"Transient network failure during goopdl {action}: {combined}",
                hint="Check network connectivity and retry.",
            )
        if "not found" in low or "404" in low:
            return GrapkNotFoundError(
                f"Application not found on Google Play during {action}: {combined}",
            )
        return GrapkExecutionError(
            f"goopdl failed during {action} (exit code {res.returncode}): {combined or 'unknown error'}"
        )
