"""Adapter for the native ipatool (Kosthi/ipatool-rs) Apple App Store CLI engine."""

from __future__ import annotations

import getpass
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from .. import __version__
from ..installer import (
    LOCKED_IPATOOL_VERSION,
    ensure_tool_installed,
    find_managed_tool,
    prefer_managed_tools,
)
from ..models import (
    DEFAULT_APPLE_PLATFORM,
    GrapkAuthError,
    GrapkDependencyError,
    GrapkExecutionError,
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
    validate_apple_app_id,
    validate_apple_platform,
    validate_country,
    validate_package_id,
)

IPATOOL_INSTALL_URL = "https://github.com/Kosthi/ipatool-rs"
_VERSION_RE = re.compile(r"ipatool\s+v?([0-9]+(?:\.[0-9]+)*[^\s]*)", re.IGNORECASE)
_SENSITIVE_ACCOUNT_KEYS = ("password", "password_token")


def _extract_json_payload(text: str) -> Any:
    """Extract the first JSON object or array from CLI stdout."""
    clean = (text or "").strip()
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


def _scrub_account_dict(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Remove password and password_token from ipatool account JSON immediately."""
    cleaned: Dict[str, Any] = {}
    for k, v in raw.items():
        if k.lower() in _SENSITIVE_ACCOUNT_KEYS:
            continue
        cleaned[k] = v
    return cleaned


class IpatoolAdapter:
    """Wrapper around the native ipatool (Rust) executable for iOS/macOS App Store packages."""

    def __init__(
        self,
        *,
        binary: Optional[str] = None,
        runner: SubprocessRunner = run_subprocess,
        auto_install: bool = False,
        prefer_managed: Optional[bool] = None,
        keychain_passphrase: Optional[str] = None,
    ) -> None:
        self._explicit_binary = binary
        self._runner = runner
        self._auto_install = auto_install
        self._prefer_managed = prefer_managed
        self._keychain_passphrase = keychain_passphrase

    def detect_binary(self) -> Optional[str]:
        """Locate the ipatool executable via override, PATH, or managed locked cache."""
        if self._explicit_binary:
            return self._explicit_binary
        managed = find_managed_tool("ipatool")
        if prefer_managed_tools(self._prefer_managed) and managed:
            return managed
        found = shutil.which("ipatool")
        if found:
            return found
        return managed

    def require_binary(self) -> str:
        """Return the ipatool executable path, auto-installing locked version if enabled."""
        exe = self.detect_binary()
        if not exe and self._auto_install:
            exe = ensure_tool_installed(
                "ipatool",
                prefer_managed=prefer_managed_tools(self._prefer_managed),
                runner=self._runner,
            )
        if not exe:
            raise GrapkDependencyError(
                "ipatool executable was not found on PATH.",
                hint=(
                    f"Run `grapk.py install ipatool` to install locked ipatool {LOCKED_IPATOOL_VERSION}, "
                    f"or install via Homebrew (`brew install Kosthi/tap/ipatool-rs`) from {IPATOOL_INSTALL_URL}."
                ),
            )
        return exe

    def get_version(self) -> Optional[str]:
        """Return installed ipatool version string if available."""
        exe = self.detect_binary()
        if not exe:
            return None
        res = self._runner([exe, "--version"], timeout=10)
        combined = f"{res.stdout}\n{res.stderr}".strip()
        match = _VERSION_RE.search(combined)
        if match:
            return match.group(1)
        return combined.splitlines()[0].strip()[:48] if combined else None

    def _effective_passphrase(self, keychain_passphrase: Optional[str] = None) -> Optional[str]:
        return keychain_passphrase or self._keychain_passphrase or os.environ.get("GRAPK_IPATOOL_KEYCHAIN_PASSPHRASE")

    def _common_flags(
        self,
        *,
        non_interactive: bool = True,
        json_format: bool = False,
        keychain_passphrase: Optional[str] = None,
    ) -> List[str]:
        flags: List[str] = []
        if json_format:
            flags.extend(["--format", "json"])
        if non_interactive:
            flags.append("--non-interactive")
        kp = self._effective_passphrase(keychain_passphrase)
        if kp:
            flags.extend(["--keychain-passphrase", kp])
        return flags

    def _map_error(self, res: ProcessOutput, action: str, *, email: Optional[str] = None) -> Exception:
        combined = redact_secrets(f"{res.stdout}\n{res.stderr}".strip())
        low = combined.lower()

        if "two-factor" in low or "auth code" in low or "--auth-code" in low or "authcoderequired" in low:
            return GrapkAuthError(
                f"Apple ID login requires a 2FA verification code ({action}): {combined}",
                hint=(
                    "Enter the 6-digit Apple 2FA code shown on your trusted device and re-run "
                    "`grapk.py auth login --email <your-apple-id> --auth-code <code>`."
                ),
                details={"requires_2fa": True, "email": email},
            )
        if "not logged in" in low or "failed to load credentials" in low or "auth login" in low or "token expired" in low:
            return GrapkAuthError(
                f"Apple App Store authentication required ({action}): {combined}",
                hint="Sign in first with `grapk.py auth login --email <your-apple-id>` (or reuse your existing `ipatool auth login` keychain session).",
            )
        if "password required in non-interactive mode" in low or "login rejected" in low or "bad credentials" in low:
            return GrapkAuthError(
                f"Apple ID authentication failed ({action}): {combined}",
                hint="Verify your Apple ID email, password, and 2FA code.",
            )
        if "license not found" in low:
            return GrapkAuthError(
                f"No App Store license found on your Apple ID ({action}): {combined}",
                hint="Ensure this is a free app and pass `--purchase` (enabled by default in Grapk), or install/acquire it once via the App Store.",
            )
        if "version" in low and "not found" in low:
            return GrapkNotFoundError(
                f"Requested App Store version was not found ({action}): {combined}",
                hint="Run `grapk.py versions <bundle-id> --source app-store` to inspect available version IDs.",
            )
        if "not found" in low or "no results found" in low or "app not found" in low:
            return GrapkNotFoundError(
                f"Application was not found on the Apple App Store ({action}): {combined}",
                hint="Check the bundle ID, numeric App Store ID, or storefront country (`--country`).",
            )
        if "429" in low or "rate limit" in low or "too many requests" in low:
            return GrapkRateLimitError(
                f"Apple App Store rate-limited the request ({action}): {combined}",
                hint="Wait before retrying.",
            )
        if res.timed_out or any(tok in low for tok in ("timed out", "connection", "network", "dns", "tls")):
            return GrapkTransientError(
                f"Transient network failure while invoking ipatool ({action}): {combined}",
                hint="Check your internet connection and retry.",
            )
        return GrapkExecutionError(
            f"ipatool failed during {action} (exit code {res.returncode}): {combined or 'no output'}",
            exit_code=res.returncode or 1,
        )

    def auth_status(self, *, keychain_passphrase: Optional[str] = None) -> Dict[str, Any]:
        """Inspect active Apple ID session without ever exposing password or password_token."""
        exe = self.detect_binary()
        if not exe:
            return {
                "available": False,
                "logged_in": False,
                "mode": "unavailable",
                "detail": f"ipatool not installed (run `grapk.py install ipatool` or `brew install Kosthi/tap/ipatool-rs`)",
            }

        argv = [exe, "auth", "info", *self._common_flags(non_interactive=True, json_format=True, keychain_passphrase=keychain_passphrase)]
        res = self._runner(argv, timeout=20)
        if res.returncode != 0:
            clean_err = redact_secrets(f"{res.stdout}\n{res.stderr}".strip())
            return {
                "available": True,
                "logged_in": False,
                "mode": "unauthenticated",
                "detail": clean_err or "Not logged in (run `grapk.py auth login --email <your-apple-id>`).",
            }

        parsed = _extract_json_payload(res.stdout)
        if isinstance(parsed, dict):
            safe = _scrub_account_dict(parsed)
            return {
                "available": True,
                "logged_in": True,
                "mode": "apple-id-keychain",
                "name": safe.get("name"),
                "email": safe.get("email"),
                "directory_services_id": safe.get("directory_services_id"),
                "store_front": safe.get("store_front"),
                "pod": safe.get("pod"),
            }

        # Fallback parse for text-only output
        clean_txt = redact_secrets(res.stdout)
        info_map: Dict[str, str] = {}
        for line in clean_txt.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                info_map[k.strip().lower()] = v.strip()
        return {
            "available": True,
            "logged_in": bool(info_map.get("email") or info_map.get("dsid")),
            "mode": "apple-id-keychain" if (info_map.get("email") or info_map.get("dsid")) else "unknown",
            "name": info_map.get("name"),
            "email": info_map.get("email"),
            "directory_services_id": info_map.get("dsid"),
            "store_front": info_map.get("store"),
            "pod": info_map.get("pod"),
        }

    def auth_login(
        self,
        *,
        email: str,
        password: Optional[str] = None,
        auth_code: Optional[str] = None,
        interactive: bool = True,
        keychain_passphrase: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Sign in to Apple ID via ipatool, handling 2FA cleanly without exposing credentials."""
        clean_email = (email or "").strip()
        if not clean_email or "@" not in clean_email:
            raise GrapkValidationError(f"Invalid Apple ID email address: {email!r}.")

        exe = self.require_binary()
        eff_password = password
        if not eff_password:
            if interactive and sys.stdin.isatty():
                eff_password = getpass.getpass(f"Apple ID Password for {clean_email}: ")
            if not eff_password:
                raise GrapkAuthError(
                    "Apple ID password is required to sign in.",
                    hint="Run interactively or supply password via `--password-stdin`.",
                )

        def _invoke(code: Optional[str]) -> ProcessOutput:
            argv = [
                exe,
                "auth",
                "login",
                "--email",
                clean_email,
                "--password",
                eff_password,
            ]
            if code:
                argv.extend(["--auth-code", code.strip()])
            argv.extend(self._common_flags(non_interactive=True, json_format=True, keychain_passphrase=keychain_passphrase))
            return self._runner(argv, timeout=60)

        res = _invoke(auth_code)
        if res.returncode != 0:
            err = self._map_error(res, "auth login", email=clean_email)
            if (
                isinstance(err, GrapkAuthError)
                and err.details.get("requires_2fa")
                and not auth_code
                and interactive
                and sys.stdin.isatty()
            ):
                print("Apple requested a two-factor authentication code for this Apple ID.", file=sys.stderr)
                entered_code = input("Two-factor code: ").strip()
                if not entered_code:
                    raise err
                res = _invoke(entered_code)
                if res.returncode != 0:
                    raise self._map_error(res, "auth login (2FA)", email=clean_email)
            else:
                raise err

        parsed = _extract_json_payload(res.stdout)
        safe = _scrub_account_dict(parsed) if isinstance(parsed, dict) else {}
        return {
            "logged_in": True,
            "mode": "apple-id-keychain",
            "name": safe.get("name"),
            "email": safe.get("email") or clean_email,
            "directory_services_id": safe.get("directory_services_id"),
            "store_front": safe.get("store_front"),
            "pod": safe.get("pod"),
        }

    def auth_revoke(self, *, keychain_passphrase: Optional[str] = None) -> Dict[str, Any]:
        """Remove saved Apple ID credentials from ipatool keychain."""
        exe = self.require_binary()
        argv = [exe, "auth", "revoke", *self._common_flags(non_interactive=True, json_format=False, keychain_passphrase=keychain_passphrase)]
        res = self._runner(argv, timeout=20)
        if res.returncode != 0:
            raise self._map_error(res, "auth revoke")
        return {"logged_in": False, "revoked": True, "detail": "Apple ID credentials removed from ipatool keychain."}

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        platform: str = DEFAULT_APPLE_PLATFORM,
        country: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Search Apple App Store via ipatool (`--format json`)."""
        clean_query = (query or "").strip()
        if not clean_query:
            raise GrapkValidationError("Search query cannot be empty.")

        exe = self.require_binary()
        eff_platform = validate_apple_platform(platform)
        eff_country = validate_country(country) or "US"
        capped = max(1, min(int(limit), 50))

        argv = [
            exe,
            "search",
            clean_query,
            "--limit",
            str(capped),
            "--platform",
            eff_platform,
            "--country",
            eff_country,
            *self._common_flags(non_interactive=True, json_format=True),
        ]
        res = self._runner(argv, timeout=45)
        if res.returncode != 0:
            # `ipatool search` prints "No results found" cleanly; avoid throwing on empty search
            low = (res.stdout + "\n" + res.stderr).lower()
            if "no results" in low:
                return {
                    "supported": True,
                    "source": "app-store",
                    "results": [],
                    "discovery_method": f"ipatool search ({eff_platform}, {eff_country})",
                }
            raise self._map_error(res, f"search {clean_query!r}")

        parsed = _extract_json_payload(res.stdout)
        items = parsed if isinstance(parsed, list) else (parsed.get("apps", []) if isinstance(parsed, dict) else [])
        results: List[Dict[str, Any]] = []
        for idx, item in enumerate(items[:capped], start=1):
            if not isinstance(item, dict):
                continue
            track_id = item.get("trackId") or item.get("id")
            bundle_id = item.get("bundleId") or item.get("bundle_id") or item.get("bundleID")
            name = item.get("trackName") or item.get("name") or bundle_id or str(track_id)
            price = item.get("price", 0.0)
            results.append(
                {
                    "rank": idx,
                    "title": name,
                    "package_id": bundle_id or (str(track_id) if track_id else None),
                    "app_id": str(track_id) if track_id is not None else None,
                    "version_name": item.get("version"),
                    "price": price,
                    "developer": item.get("artistName") or item.get("sellerName"),
                    "store_url": (
                        item.get("trackViewUrl")
                        or (f"https://apps.apple.com/{eff_country.lower()}/app/id{track_id}" if track_id else None)
                    ),
                }
            )

        return {
            "supported": True,
            "source": "app-store",
            "results": results,
            "discovery_method": f"ipatool search ({eff_platform}, {eff_country})",
        }

    def _itunes_lookup(
        self,
        *,
        bundle_id: Optional[str] = None,
        app_id: Optional[str] = None,
        country: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        params: Dict[str, str] = {}
        if app_id:
            params["id"] = validate_apple_app_id(app_id)
        elif bundle_id:
            params["bundleId"] = validate_package_id(bundle_id)
        else:
            return None
        if country:
            params["country"] = validate_country(country) or "US"

        url = f"https://itunes.apple.com/lookup?{urlencode(params)}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": f"Grapk/{__version__} (+https://github.com/yusriltakeuchi/grapk)",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            return None

        results = data.get("results") if isinstance(data, dict) else None
        if isinstance(results, list) and results and isinstance(results[0], dict):
            return results[0]
        return None

    @staticmethod
    def _split_target_spec(target: str) -> Dict[str, Optional[str]]:
        clean = (target or "").strip()
        if not clean:
            raise GrapkValidationError("App Store target cannot be empty.")
        if clean.isdigit():
            return {"app_id": validate_apple_app_id(clean), "bundle_id": None}
        return {"app_id": None, "bundle_id": validate_package_id(clean)}

    def info(
        self,
        target: str,
        *,
        country: Optional[str] = None,
        platform: str = DEFAULT_APPLE_PLATFORM,
        keychain_passphrase: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return Apple App Store application metadata via public iTunes Lookup (+ ipatool versions if logged in)."""
        spec = self._split_target_spec(target)
        eff_country = validate_country(country)
        item = self._itunes_lookup(
            bundle_id=spec["bundle_id"],
            app_id=spec["app_id"],
            country=eff_country,
        )

        # Fallback to `ipatool search` if direct lookup missed
        if item is None and spec["bundle_id"]:
            try:
                sr = self.search(spec["bundle_id"], limit=5, platform=platform, country=eff_country or "US")
                match = next(
                    (r for r in sr.get("results", []) if r.get("package_id") == spec["bundle_id"]),
                    sr["results"][0] if sr.get("results") else None,
                )
                if match:
                    item = {
                        "bundleId": match.get("package_id"),
                        "trackId": match.get("app_id"),
                        "trackName": match.get("title"),
                        "version": match.get("version_name"),
                        "artistName": match.get("developer"),
                        "price": match.get("price", 0.0),
                        "trackViewUrl": match.get("store_url"),
                    }
            except GrapkDependencyError:
                pass

        if item is None:
            raise GrapkNotFoundError(
                f"Application {target!r} was not found on the Apple App Store"
                + (f" ({eff_country})" if eff_country else "") + ".",
                hint="Verify the bundle ID, numeric App Store ID, or try passing `--country US` / `--country ID`.",
            )

        bundle_id = str(item.get("bundleId") or spec["bundle_id"] or "")
        app_id_str = str(item.get("trackId") or spec["app_id"] or "")
        versions: List[Dict[str, Any]] = []
        auth_note = "Sign in via `grapk.py auth login` to list historical App Store version IDs and download IPAs."
        auth = self.auth_status(keychain_passphrase=keychain_passphrase)
        if auth.get("logged_in"):
            try:
                versions = self.list_versions(bundle_id or app_id_str, keychain_passphrase=keychain_passphrase)
                auth_note = f"Authenticated Apple ID: {auth.get('email') or 'active keychain session'}."
            except Exception:
                versions = []
                auth_note = f"Authenticated Apple ID ({auth.get('email') or 'keychain'}); historical version listing unavailable for this app/license."

        rating_val = item.get("averageUserRating")
        downloads_hint = f"{item['userRatingCount']} ratings" if item.get("userRatingCount") is not None else None

        return {
            "package_id": bundle_id or app_id_str,
            "app_id": app_id_str or None,
            "name": item.get("trackName") or bundle_id or app_id_str,
            "developer": item.get("artistName") or item.get("sellerName"),
            "version_name": item.get("version"),
            "version_code": versions[0]["version_code"] if versions else None,
            "price": item.get("price"),
            "currency": item.get("currency"),
            "minimum_os_version": item.get("minimumOsVersion"),
            "content_size_bytes": int(item["fileSizeBytes"]) if str(item.get("fileSizeBytes") or "").isdigit() else None,
            "rating": f"{float(rating_val):.2f}" if isinstance(rating_val, (int, float)) else None,
            "downloads": downloads_hint,
            "store_url": item.get("trackViewUrl") or (f"https://apps.apple.com/app/id{app_id_str}" if app_id_str else None),
            "versions": versions,
            "metadata_note": auth_note,
        }

    def list_versions(
        self,
        target: str,
        *,
        keychain_passphrase: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List App Store external version IDs for an app (requires active Apple ID login)."""
        exe = self.require_binary()
        spec = self._split_target_spec(target)
        id_args = ["-i", spec["app_id"]] if spec["app_id"] else ["-b", spec["bundle_id"] or ""]
        common = self._common_flags(non_interactive=True, json_format=True, keychain_passphrase=keychain_passphrase)

        # Kosthi/ipatool-rs uses `version list`; coleleavitt/ipatool-rs uses `list-versions`.
        argv = [exe, "version", "list", *id_args, *common]
        res = self._runner(argv, timeout=45)
        if res.returncode != 0 and "unrecognized subcommand 'version'" in (res.stderr + res.stdout).lower():
            res = self._runner([exe, "list-versions", *id_args, *common], timeout=45)

        if res.returncode != 0:
            raise self._map_error(res, f"list versions for {target}")

        parsed = _extract_json_payload(res.stdout)
        entries: List[Dict[str, Any]] = []
        if isinstance(parsed, dict):
            latest_id = parsed.get("latest_external_version_id")
            for v in parsed.get("versions") or []:
                if not isinstance(v, dict):
                    continue
                ext_id = str(v.get("external_version_id") or "")
                ver_str = v.get("version_string")
                entries.append(
                    {
                        "version_name": str(ver_str) if ver_str else ext_id,
                        "version_code": ext_id,
                        "latest": bool(latest_id and ext_id == str(latest_id)),
                    }
                )
        entries.reverse()
        entries.sort(key=lambda item: 0 if item.get("latest") else 1)
        return entries

    def download(
        self,
        target: str,
        *,
        output_dir: Path,
        version: Optional[str] = None,
        purchase: bool = True,
        platform: str = DEFAULT_APPLE_PLATFORM,
        keychain_passphrase: Optional[str] = None,
        timeout: int = 600,
    ) -> Dict[str, Any]:
        """Download an iOS/macOS .ipa from the Apple App Store via ipatool."""
        exe = self.require_binary()
        auth = self.auth_status(keychain_passphrase=keychain_passphrase)
        if not auth.get("logged_in"):
            raise GrapkAuthError(
                "Apple ID login is required before downloading from the Apple App Store.",
                hint=(
                    "Run `grapk.py auth login --email <your-apple-id>` (interactive password + 2FA prompt) "
                    "or authenticate once via `ipatool auth login` to reuse your saved Keychain session."
                ),
            )

        spec = self._split_target_spec(target)
        eff_platform = validate_apple_platform(platform)
        resolved_version_id: Optional[str] = None
        if version:
            clean_ver = str(version).strip()
            if clean_ver.isdigit():
                resolved_version_id = clean_ver
            else:
                versions = self.list_versions(target, keychain_passphrase=keychain_passphrase)
                match = next(
                    (
                        v
                        for v in versions
                        if clean_ver in (str(v.get("version_name") or ""), str(v.get("version_code") or ""))
                    ),
                    None,
                )
                if not match:
                    raise GrapkNotFoundError(
                        f"Requested version {version!r} was not found on the App Store for {target}."
                    )
                resolved_version_id = str(match["version_code"])

        output_dir.mkdir(parents=True, exist_ok=True)
        base_label = spec["bundle_id"] or f"app_{spec['app_id']}"
        ver_label = resolved_version_id or "latest"
        dest_path = output_dir / f"{base_label}-{ver_label}.ipa"

        # Kosthi/ipatool-rs requires a file path for `-o` (a directory triggers `os error 21`).
        argv = [exe, "download"]
        if spec["app_id"]:
            argv.extend(["-i", spec["app_id"]])
        else:
            argv.extend(["-b", spec["bundle_id"] or ""])
        if resolved_version_id:
            argv.extend(["--version-id", resolved_version_id])
        if purchase:
            argv.append("--purchase")
        argv.extend(["--platform", eff_platform, "-o", str(dest_path)])
        argv.extend(self._common_flags(non_interactive=True, json_format=False, keychain_passphrase=keychain_passphrase))

        res = self._runner(argv, timeout=timeout)
        if res.returncode != 0:
            raise self._map_error(res, f"download {target}")

        # Handle directory output fallback if a newer coleleavitt build saved an .ipa inside dest_path
        if dest_path.is_dir():
            ipa_candidates = sorted(dest_path.glob("*.ipa"))
            if ipa_candidates:
                dest_path = ipa_candidates[0]
        if not dest_path.is_file():
            fallback_ipas = sorted(output_dir.glob("*.ipa"))
            if fallback_ipas:
                dest_path = fallback_ipas[0]

        combined = redact_secrets(f"{res.stdout}\n{res.stderr}")
        app_name_m = re.search(r"Found:\s*(.+?)\s*\(app id:\s*(\d+)\)", combined)
        ver_id_m = re.search(r"Downloading (?:latest )?version id:\s*(\d+)", combined)

        return {
            "application_name": app_name_m.group(1).strip() if app_name_m else None,
            "app_id": app_name_m.group(2) if app_name_m else spec["app_id"],
            "version_code": (ver_id_m.group(1) if ver_id_m else resolved_version_id),
            "platform": eff_platform,
            "purchased": purchase,
            "ipa_path": str(dest_path),
            "account_email": auth.get("email"),
        }
