"""Adapter for the apkeep multi-source APK downloader engine."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from ..installer import (
    LOCKED_APKEEP_VERSION,
    ensure_tool_installed,
    find_managed_tool,
    prefer_managed_tools,
)
from ..models import (
    APKEEP_ARCH_MAP,
    APKPURE_SECURITY_WARNING,
    DEFAULT_APKEEP_SOURCES,
    GrapkAuthError,
    GrapkDependencyError,
    GrapkExecutionError,
    GrapkNotFoundError,
    GrapkRateLimitError,
    GrapkRoutingError,
    GrapkSecurityError,
    GrapkTransientError,
    GrapkValidationError,
    ProcessOutput,
    SOURCE_APK_PURE,
    SOURCE_F_DROID,
    SOURCE_GOOGLE_PLAY,
)
from ..process import (
    PACKAGE_ID_RE,
    SubprocessRunner,
    fetch_json,
    redact_secrets,
    run_subprocess,
    validate_package_id,
    validate_version,
)
from ..router import ensure_not_silent_google_play_apkeep

APKEEP_INSTALL_URL = "https://github.com/EFForg/apkeep"
_VERSION_RE = re.compile(r"apkeep\s+([0-9]+(?:\.[0-9]+)*[^\s]*)", re.IGNORECASE)
_POSSIBLE_VALUES_RE = re.compile(r"\[possible values:\s*([^\]]+)\]", re.IGNORECASE)


class ApkeepAdapter:
    """Wrapper around the native apkeep executable."""

    def __init__(
        self,
        *,
        binary: Optional[str] = None,
        runner: SubprocessRunner = run_subprocess,
        http_getter: Any = fetch_json,
        auto_install: bool = False,
        prefer_managed: Optional[bool] = None,
        allow_brew_fallback: bool = False,
    ) -> None:
        self._explicit_binary = binary
        self._runner = runner
        self._http_getter = http_getter
        self._auto_install = auto_install
        self._prefer_managed = prefer_managed
        self._allow_brew_fallback = allow_brew_fallback

    def detect_binary(self) -> Optional[str]:
        """Locate the apkeep executable via override, PATH, or managed locked cache."""
        if self._explicit_binary:
            return self._explicit_binary
        managed = find_managed_tool("apkeep")
        if prefer_managed_tools(self._prefer_managed) and managed:
            return managed
        found = shutil.which("apkeep")
        if found:
            return found
        return managed

    def require_binary(self) -> str:
        """Return the apkeep executable path, auto-installing locked version if enabled."""
        exe = self.detect_binary()
        if not exe and self._auto_install:
            exe = ensure_tool_installed(
                "apkeep",
                prefer_managed=prefer_managed_tools(self._prefer_managed),
                allow_brew_fallback=self._allow_brew_fallback,
                runner=self._runner,
            )
        if not exe:
            raise GrapkDependencyError(
                "apkeep executable was not found on PATH.",
                hint=(
                    f"Run `grapk.py install apkeep` to install locked apkeep {LOCKED_APKEEP_VERSION}, "
                    f"or install manually from {APKEEP_INSTALL_URL}."
                ),
            )
        return exe

    def get_version(self) -> Optional[str]:
        """Return installed apkeep version string if available."""
        exe = self.detect_binary()
        if not exe:
            return None
        res = self._runner([exe, "--version"], timeout=15)
        if res.returncode != 0:
            return None
        text = (res.stdout + "\n" + res.stderr).strip()
        match = _VERSION_RE.search(text)
        return match.group(1) if match else text.splitlines()[0][:64]

    def check_help(self) -> bool:
        """Verify that `apkeep --help` executes cleanly."""
        exe = self.detect_binary()
        if not exe:
            return False
        res = self._runner([exe, "--help"], timeout=15)
        return res.returncode == 0

    def discover_sources(self) -> Tuple[str, ...]:
        """Discover supported download-source IDs from `apkeep --help`."""
        exe = self.detect_binary()
        if not exe:
            return DEFAULT_APKEEP_SOURCES
        try:
            res = self._runner([exe, "--help"], timeout=15)
        except OSError:
            return DEFAULT_APKEEP_SOURCES
        if res.returncode != 0:
            return DEFAULT_APKEEP_SOURCES
        match = _POSSIBLE_VALUES_RE.search(res.stdout + "\n" + res.stderr)
        if not match:
            return DEFAULT_APKEEP_SOURCES
        parsed = tuple(
            item.strip()
            for item in match.group(1).split(",")
            if item.strip()
        )
        return parsed or DEFAULT_APKEEP_SOURCES

    def translate_arch(self, arch: Optional[str]) -> Optional[str]:
        """Translate Grapk/goopdl architecture names into verified apkeep ABI strings."""
        if not arch:
            return None
        norm = arch.strip().lower()
        if norm == "tv":
            raise GrapkValidationError(
                "Architecture 'tv' is a Google Play/goopdl device profile category and has no direct apkeep ABI equivalent.",
                hint="Use an explicit ABI such as arm64, armv7, x86, or x86_64 for apkeep sources.",
            )
        if norm not in APKEEP_ARCH_MAP:
            raise GrapkValidationError(
                f"Unsupported architecture {arch!r} for apkeep. "
                f"Choose from: {', '.join(APKEEP_ARCH_MAP)}."
            )
        return APKEEP_ARCH_MAP[norm]

    def search(
        self,
        query: str,
        *,
        source: str,
        limit: int = 10,
    ) -> Dict[str, Any]:
        """Search via source-specific catalog when officially available."""
        clean_query = (query or "").strip()
        if not clean_query:
            raise GrapkValidationError("Search query cannot be empty.")

        if source != SOURCE_F_DROID:
            return {
                "supported": False,
                "source": source,
                "results": [],
                "message": (
                    f"apkeep does not provide a generic search command for '{source}'. "
                    "Provide the exact Android package ID (e.g. com.example.app) or a store URL."
                ),
            }

        url = f"https://search.f-droid.org/api/search_apps?q={quote(clean_query)}"
        payload = self._http_getter(url, timeout=15)
        apps = payload.get("apps", []) if isinstance(payload, dict) else []
        results: List[Dict[str, Any]] = []
        for idx, item in enumerate(apps[: max(1, min(limit, 50))], 1):
            if not isinstance(item, dict):
                continue
            item_url = str(item.get("url") or "")
            pkg = item_url.rstrip("/").split("/")[-1] if item_url else ""
            if not PACKAGE_ID_RE.match(pkg):
                continue
            results.append(
                {
                    "rank": idx,
                    "title": item.get("name") or pkg,
                    "package_id": pkg,
                    "summary": item.get("summary"),
                    "store_url": item_url,
                }
            )
        return {
            "supported": True,
            "source": source,
            "results": results,
            "discovery_method": "F-Droid official search API (search.f-droid.org)",
        }

    def list_versions(
        self,
        package_id: str,
        *,
        source: str,
        arch: Optional[str] = None,
        allow_google_play_fallback: bool = False,
    ) -> List[Dict[str, Any]]:
        """List available versions using `apkeep -l -a <pkg> -d <source>`."""
        exe = self.require_binary()
        pkg = validate_package_id(package_id)
        if source == SOURCE_GOOGLE_PLAY and not allow_google_play_fallback:
            raise GrapkSecurityError(
                "Refusing to query Google Play via apkeep without explicit fallback opt-in."
            )

        argv = [exe, "-l", "-a", pkg, "-d", source]
        options: List[str] = []
        if source == SOURCE_F_DROID:
            options.append("output_format=json")
        if arch:
            mapped_arch = self.translate_arch(arch)
            if mapped_arch:
                options.append(f"arch={mapped_arch}")
        if options:
            argv.extend(["-o", ",".join(options)])

        ensure_not_silent_google_play_apkeep(argv, allow_fallback=allow_google_play_fallback)
        res = self._runner(argv, timeout=60)
        if res.returncode != 0:
            raise self._map_error(res, source, f"list versions for {pkg}")

        return self._parse_versions_output(res.stdout, source=source)

    def info(
        self,
        package_id: str,
        *,
        source: str,
        arch: Optional[str] = None,
        allow_google_play_fallback: bool = False,
    ) -> Dict[str, Any]:
        """Retrieve available metadata and versions for an apkeep source honestly."""
        pkg = validate_package_id(package_id)
        fdroid_meta: Optional[Dict[str, Any]] = None
        if source == SOURCE_F_DROID:
            try:
                fdroid_meta = self._http_getter(
                    f"https://f-droid.org/api/v1/packages/{quote(pkg)}", timeout=15
                )
            except Exception:
                fdroid_meta = None

        versions: List[Dict[str, Any]] = []
        if self.detect_binary():
            try:
                versions = self.list_versions(
                    pkg,
                    source=source,
                    arch=arch,
                    allow_google_play_fallback=allow_google_play_fallback,
                )
            except GrapkNotFoundError:
                raise
            except Exception:
                if not fdroid_meta:
                    raise

        if fdroid_meta and isinstance(fdroid_meta, dict):
            packages = fdroid_meta.get("packages") or []
            if not versions and isinstance(packages, list):
                versions = [
                    {
                        "version_name": p.get("versionName"),
                        "version_code": p.get("versionCode"),
                    }
                    for p in packages
                    if isinstance(p, dict)
                ]
            suggested_vc = fdroid_meta.get("suggestedVersionCode")
            latest_entry = next(
                (p for p in packages if isinstance(p, dict) and p.get("versionCode") == suggested_vc),
                packages[0] if packages and isinstance(packages[0], dict) else {},
            )
            return {
                "package_id": pkg,
                "name": pkg,
                "developer": None,
                "version_name": latest_entry.get("versionName"),
                "version_code": str(suggested_vc) if suggested_vc is not None else None,
                "rating": None,
                "downloads": None,
                "store_url": f"https://f-droid.org/packages/{pkg}/",
                "versions": versions,
                "metadata_note": "F-Droid package API does not provide ratings or download counts.",
            }

        latest_v = versions[0] if versions else {}
        store_url = (
            f"https://apkpure.com/p/{pkg}"
            if source == SOURCE_APK_PURE
            else None
        )
        return {
            "package_id": pkg,
            "name": pkg,
            "developer": None,
            "version_name": latest_v.get("version_name"),
            "version_code": latest_v.get("version_code"),
            "rating": None,
            "downloads": None,
            "store_url": store_url,
            "versions": versions,
            "metadata_note": f"apkeep ({source}) provides version listings only; store ratings/developer fields are unavailable.",
        }

    def build_download_argv(
        self,
        package_id: str,
        *,
        source: str,
        output_dir: Path,
        version: Optional[str] = None,
        arch: Optional[str] = None,
        acknowledge_apkpure_risk: bool = False,
        allow_google_play_fallback: bool = False,
        ini_path: Optional[Path] = None,
    ) -> List[str]:
        """Build the exact argv array for `apkeep` with explicit -d and APKPure gate."""
        exe = self.require_binary()
        pkg = validate_package_id(package_id)

        if source == SOURCE_GOOGLE_PLAY and not allow_google_play_fallback:
            raise GrapkSecurityError(
                "Refusing to download from Google Play using apkeep without explicit fallback opt-in."
            )

        if source == SOURCE_APK_PURE and not acknowledge_apkpure_risk:
            raise GrapkSecurityError(
                APKPURE_SECURITY_WARNING,
                hint="Confirm the risk with the user and pass --acknowledge-apkpure-risk.",
            )

        app_spec = f"{pkg}@{validate_version(version)}" if version else pkg
        argv = [exe, "-a", app_spec, "-d", source]

        options: List[str] = []
        if source == SOURCE_APK_PURE:
            options.append("acknowledge_dangers=true")
        if arch:
            mapped_arch = self.translate_arch(arch)
            if mapped_arch:
                options.append(f"arch={mapped_arch}")
        if options:
            argv.extend(["-o", ",".join(options)])
        if ini_path is not None:
            argv.extend(["-i", str(ini_path)])

        argv.append(str(output_dir))
        ensure_not_silent_google_play_apkeep(argv, allow_fallback=allow_google_play_fallback)
        return argv

    def download(
        self,
        package_id: str,
        *,
        source: str,
        output_dir: Path,
        version: Optional[str] = None,
        arch: Optional[str] = None,
        acknowledge_apkpure_risk: bool = False,
        allow_google_play_fallback: bool = False,
        ini_path: Optional[Path] = None,
        timeout: int = 900,
    ) -> Dict[str, Any]:
        """Execute an apkeep download and return captured command diagnostics."""
        argv = self.build_download_argv(
            package_id,
            source=source,
            output_dir=output_dir,
            version=version,
            arch=arch,
            acknowledge_apkpure_risk=acknowledge_apkpure_risk,
            allow_google_play_fallback=allow_google_play_fallback,
            ini_path=ini_path,
        )
        res = self._runner(argv, timeout=timeout)
        if res.returncode != 0:
            raise self._map_error(res, source, f"download {package_id}")

        clean_out = redact_secrets(res.stdout)
        clean_err = redact_secrets(res.stderr)
        combined_low = (clean_out + "\n" + clean_err).lower()
        if "could not be verified" in combined_low or "verification failed" in combined_low:
            raise GrapkExecutionError(
                f"apkeep reported a repository verification error for {package_id}: {clean_err or clean_out}"
            )

        return {
            "argv": argv,
            "stdout": clean_out,
            "stderr": clean_err,
        }

    def _parse_versions_output(self, stdout: str, *, source: str) -> List[Dict[str, Any]]:
        raw = (stdout or "").strip()
        if not raw:
            return []

        json_candidate = raw
        if "{" in raw and not raw.startswith(("[", "{")):
            json_candidate = raw[raw.find("{"):]

        if source == SOURCE_F_DROID or json_candidate.startswith(("[", "{")):
            try:
                parsed = json.loads(json_candidate)
                items: Any = None
                reverse_ascending = False
                if isinstance(parsed, dict):
                    if "versions" in parsed and isinstance(parsed["versions"], list):
                        items = parsed["versions"]
                    elif isinstance(parsed.get("apps"), dict):
                        for app_data in parsed["apps"].values():
                            if isinstance(app_data, dict) and isinstance(app_data.get("available_versions"), list):
                                items = app_data["available_versions"]
                                reverse_ascending = True
                                break
                elif isinstance(parsed, list):
                    items = parsed

                if isinstance(items, list):
                    results: List[Dict[str, Any]] = []
                    for entry in items:
                        if isinstance(entry, dict):
                            v_name = (
                                entry.get("version_name")
                                or entry.get("versionName")
                                or entry.get("version")
                            )
                            v_code = entry.get("version_code") or entry.get("versionCode")
                            results.append(
                                {
                                    "version_name": str(v_name) if v_name is not None else None,
                                    "version_code": str(v_code) if v_code is not None else None,
                                }
                            )
                        else:
                            results.append({"version_name": str(entry), "version_code": None})
                    if reverse_ascending:
                        results.reverse()
                    return results
            except json.JSONDecodeError:
                pass

        versions: List[Dict[str, Any]] = []
        for line in raw.splitlines():
            clean = line.strip()
            if not clean or clean.lower().startswith(("versions available", "available versions")):
                continue
            clean = clean.lstrip("-* ").strip()
            if clean:
                versions.append({"version_name": clean, "version_code": None})
        return versions

    def _map_error(self, res: ProcessOutput, source: str, action: str) -> Exception:
        combined = redact_secrets(res.stderr + "\n" + res.stdout).strip()
        low = combined.lower()

        if res.timed_out:
            return GrapkTransientError(
                f"apkeep timed out during {action} on {source}.",
                hint="Retry later or check network connectivity.",
            )
        if "panicked at" in low or res.returncode == 101:
            url_match = re.search(r'url:\s*"([^"]+)"', combined)
            msg_match = re.search(r'message:\s*"([^"]+)"', combined)
            endpoint = url_match.group(1) if url_match else source
            detail = msg_match.group(1) if msg_match else "upstream request error"
            if any(tok in low for tok in ("host name mismatch", "certificate", "tls", "ssl")):
                return GrapkExecutionError(
                    f"apkeep crashed while contacting {source} ({endpoint}): TLS/certificate error ({detail}).",
                    hint=(
                        f"The {source} endpoint failed TLS verification (possibly blocked, intercepted, or misconfigured on the CDN/network). "
                        "Check your network/DNS or use Google Play / F-Droid instead."
                    ),
                )
            return GrapkTransientError(
                f"apkeep crashed during {action} on {source} ({endpoint}): {detail}.",
                hint="Retry later or switch to another supported source if the upstream endpoint remains unreachable.",
            )
        if "invalid value" in low and "download-source" in low:
            return GrapkRoutingError(
                f"apkeep rejected download source '{source}': {combined}"
            )
        if "acknowledge_dangers" in low:
            return GrapkSecurityError(APKPURE_SECURITY_WARNING)
        if any(tok in low for tok in ("oauth", "aas_token", "auth_token", "email", "401", "403", "unauthorized")):
            return GrapkAuthError(
                f"apkeep authentication failed for {source}: {combined}",
                hint="Check your source credentials or apkeep.ini configuration.",
            )
        if any(tok in low for tok in ("version not found", "no matching version", "could not find version")):
            return GrapkNotFoundError(
                f"Requested version is unavailable on {source}: {combined}",
                hint=f"Run `grapk.py versions <package> --source {source}` to inspect available versions.",
            )
        if any(tok in low for tok in ("404", "not found", "no such app", "package not found", "could not find app")):
            return GrapkNotFoundError(
                f"Application not found on {source}: {combined}",
                hint="Verify the exact package ID for that repository.",
            )
        if "429" in low or "too many requests" in low or "rate limit" in low:
            return GrapkRateLimitError(
                f"{source} rate-limited the apkeep request during {action}.",
                hint="Wait before retrying and lower bulk concurrency.",
            )
        if any(tok in low for tok in ("dns", "timed out", "connection", "502", "503", "504", "network")):
            return GrapkTransientError(
                f"Network/repository error from {source} during {action}: {combined}",
                hint="Retry once the repository is reachable.",
            )
        if "invalid option" in low or "invalid argument" in low:
            return GrapkValidationError(f"Invalid apkeep configuration for {source}: {combined}")
        return GrapkExecutionError(
            f"apkeep failed for {source} during {action} (exit code {res.returncode}): {combined or 'unknown error'}"
        )
