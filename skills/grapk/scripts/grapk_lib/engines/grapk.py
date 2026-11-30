"""Extensible custom multi-source engine adapter (`GrapkAdapter`) for Grapk."""

from __future__ import annotations

import os
import shutil
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import ParseResult, parse_qs, urlencode, urlparse

from .. import __version__
from ..models import (
    GrapkIntegrityError,
    GrapkNotFoundError,
    GrapkRateLimitError,
    GrapkRoutingError,
    GrapkSecurityError,
    GrapkTransientError,
    GrapkValidationError,
    SOURCE_SAMSUNG,
)
from ..process import (
    PACKAGE_ID_RE,
    redact_secrets,
    validate_arch,
    validate_country,
    validate_package_id,
)

SAMSUNG_STUB_ENDPOINT = "https://vas.samsungapps.com/stub/stubDownload.as"
DEFAULT_SAMSUNG_MODEL = "SM-S928B"
DEFAULT_SAMSUNG_SDK = "34"
DEFAULT_SAMSUNG_CSC = "DBT"

_SAMSUNG_COUNTRY_CSC_MAP: Dict[str, str] = {
    "US": "XAA",
    "DE": "DBT",
    "GB": "BTU",
    "ID": "XID",
    "IN": "INS",
    "JP": "DCM",
    "KR": "KOO",
    "SG": "XSP",
    "FR": "XEF",
    "AU": "XSA",
}

_SAMSUNG_ARCH_TO_ABI_TYPE: Dict[str, str] = {
    "arm64": "64",
    "x86_64": "64",
    "armv7": "32",
    "x86": "32",
}

_MODEL_RE_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.")

TextFetcher = Callable[[str, int], str]
BinaryDownloader = Callable[[str, Path, int], Path]


def default_fetch_text(url: str, timeout: int = 20) -> str:
    """Fetch UTF-8 text/XML over HTTPS using Python's standard library."""
    if not url.startswith("https://"):
        raise GrapkSecurityError(f"Refusing non-HTTPS custom source URL: {url}")
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"Grapk/{__version__} (+https://github.com/yusriltakeuchi/grapk)",
            "Accept": "application/xml, text/xml, */*",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise GrapkRateLimitError(
                f"Rate limited (HTTP 429) while querying {url}.",
                hint="Wait before retrying.",
            ) from exc
        if exc.code == 404:
            raise GrapkNotFoundError(f"Resource not found (HTTP 404) at {url}.") from exc
        raise GrapkTransientError(
            f"HTTP {exc.code} while querying {url}: {exc.reason}",
            hint="Retry later or check request parameters.",
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GrapkTransientError(
            f"Network error querying {url}: {exc}",
            hint="Check your internet connection and retry.",
        ) from exc


def default_download_binary(url: str, dest: Path, timeout: int = 300) -> Path:
    """Stream an APK binary over HTTPS to dest safely."""
    if not url.startswith("https://"):
        raise GrapkSecurityError(f"Refusing non-HTTPS APK download URL: {url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"Grapk/{__version__} (+https://github.com/yusriltakeuchi/grapk)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            with open(dest, "wb") as handle:
                shutil.copyfileobj(resp, handle, length=1024 * 64)
        return dest
    except urllib.error.HTTPError as exc:
        dest.unlink(missing_ok=True)
        if exc.code == 429:
            raise GrapkRateLimitError(
                "Upstream store rate-limited the download request (HTTP 429)."
            ) from exc
        if exc.code == 404:
            raise GrapkNotFoundError("Download URL returned HTTP 404 (not found).") from exc
        raise GrapkTransientError(
            f"HTTP {exc.code} downloading artifact: {exc.reason}"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        dest.unlink(missing_ok=True)
        raise GrapkTransientError(
            f"Network error downloading artifact: {exc}",
            hint="Check your internet connection and retry.",
        ) from exc


class GrapkSourceProvider(ABC):
    """Base interface for custom sources registered inside GrapkAdapter."""

    source_id: str
    display_name: str
    aliases: Tuple[str, ...] = ()
    url_hosts: Tuple[str, ...] = ()
    supports_search: bool = False

    def extract_package_from_url(self, parsed_url: ParseResult) -> Optional[str]:
        """Extract a package ID from a matched provider URL, if present."""
        qs = parse_qs(parsed_url.query)
        for key in ("appId", "id", "package"):
            vals = qs.get(key) or []
            if vals and PACKAGE_ID_RE.match(vals[0].strip()):
                return vals[0].strip()

        segments = [seg for seg in parsed_url.path.split("/") if seg]
        for seg in reversed(segments):
            if PACKAGE_ID_RE.match(seg):
                return seg
        return None

    def matches_url(self, parsed_url: ParseResult) -> bool:
        """Return True if this provider owns the URL host."""
        host = (parsed_url.netloc or "").lower().split(":")[0]
        if not host:
            return False
        return any(host == h or host.endswith(f".{h}") for h in self.url_hosts)

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Search applications on this custom source if supported."""
        return {
            "supported": False,
            "source": self.source_id,
            "results": [],
            "message": (
                f"{self.display_name} does not support keyword search via Grapk. "
                "Provide the exact Android package ID (e.g. com.sec.android.app.sbrowser) or store URL."
            ),
        }

    @abstractmethod
    def info(self, package_id: str, **kwargs: Any) -> Dict[str, Any]:
        """Return normalized metadata for the requested package ID."""

    @abstractmethod
    def list_versions(self, package_id: str, **kwargs: Any) -> List[Dict[str, Any]]:
        """Return available versions for the requested package ID."""

    @abstractmethod
    def download(
        self,
        package_id: str,
        *,
        output_dir: Path,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Download package artifacts into output_dir and return diagnostics."""


class SamsungGalaxyStoreProvider(GrapkSourceProvider):
    """Provider for Samsung Galaxy Store via Samsung's official stubDownload.as endpoint."""

    source_id = SOURCE_SAMSUNG
    display_name = "Samsung Galaxy Store"
    aliases = (
        SOURCE_SAMSUNG,
        "samsung_galaxy_store",
        "samsung galaxy store",
        "galaxy-store",
        "galaxy_store",
        "galaxystore",
        "samsung-store",
        "samsung_store",
        "samsung",
    )
    url_hosts = ("galaxystore.samsung.com", "apps.samsung.com")
    supports_search = False

    def __init__(
        self,
        *,
        text_fetcher: TextFetcher = default_fetch_text,
        file_downloader: BinaryDownloader = default_download_binary,
    ) -> None:
        self._fetch_text = text_fetcher
        self._download_binary = file_downloader

    def _resolve_params(
        self,
        *,
        arch: Optional[str] = None,
        country: Optional[str] = None,
        device_model: Optional[str] = None,
        sdk: Optional[str] = None,
        csc: Optional[str] = None,
    ) -> Dict[str, str]:
        eff_arch = validate_arch(arch) if arch else "arm64"
        if eff_arch == "tv":
            raise GrapkValidationError(
                "Architecture 'tv' is a Google Play/goopdl device profile and is not supported by Samsung Galaxy Store.",
                hint="Use arm64, armv7, x86, or x86_64.",
            )
        abi_type = _SAMSUNG_ARCH_TO_ABI_TYPE[eff_arch]

        raw_model = (device_model or os.environ.get("GRAPK_SAMSUNG_MODEL") or DEFAULT_SAMSUNG_MODEL).strip()
        if not raw_model or len(raw_model) > 40 or not set(raw_model).issubset(_MODEL_RE_CHARS):
            raise GrapkValidationError(f"Invalid Samsung device model: {raw_model!r}.")

        raw_sdk = str(sdk or os.environ.get("GRAPK_SAMSUNG_SDK") or DEFAULT_SAMSUNG_SDK).strip()
        if not raw_sdk.isdigit() or not (19 <= int(raw_sdk) <= 45):
            raise GrapkValidationError(
                f"Invalid Android SDK level for Samsung Galaxy Store: {raw_sdk!r}. Expected 19-45."
            )

        clean_country = validate_country(country) if country else None
        raw_csc = (
            csc
            or os.environ.get("GRAPK_SAMSUNG_CSC")
            or (_SAMSUNG_COUNTRY_CSC_MAP.get(clean_country) if clean_country else None)
            or DEFAULT_SAMSUNG_CSC
        ).strip().upper()
        if not raw_csc.isalnum() or not (2 <= len(raw_csc) <= 5):
            raise GrapkValidationError(f"Invalid Samsung CSC code: {raw_csc!r}.")

        return {
            "arch": eff_arch,
            "abi_type": abi_type,
            "model": raw_model,
            "sdk": raw_sdk,
            "csc": raw_csc,
        }

    def _query_stub(
        self,
        package_id: str,
        *,
        arch: Optional[str] = None,
        country: Optional[str] = None,
        device_model: Optional[str] = None,
        sdk: Optional[str] = None,
        csc: Optional[str] = None,
    ) -> Dict[str, Any]:
        pkg = validate_package_id(package_id)
        params = self._resolve_params(
            arch=arch,
            country=country,
            device_model=device_model,
            sdk=sdk,
            csc=csc,
        )
        query = urlencode(
            {
                "appId": pkg,
                "deviceId": params["model"],
                "mcc": "425",
                "mnc": "01",
                "csc": params["csc"],
                "sdkVer": params["sdk"],
                "pd": "0",
                "systemId": "1608665720954",
                "callerId": "com.sec.android.app.samsungapps",
                "abiType": params["abi_type"],
                "extuk": "0191d6627f38685f",
            }
        )
        url = f"{SAMSUNG_STUB_ENDPOINT}?{query}"
        xml_text = self._fetch_text(url, 20)
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            raise GrapkTransientError(
                f"Received invalid XML from Samsung Galaxy Store for {pkg}: {exc}"
            ) from exc

        result_code = (root.findtext("resultCode") or "").strip()
        result_msg = (root.findtext("resultMsg") or "").strip()
        download_uri = (root.findtext("downloadURI") or "").strip()
        version_code = (root.findtext("versionCode") or "").strip()
        version_name = (root.findtext("versionName") or "").strip()
        product_id = (root.findtext("productId") or "").strip()
        product_name = (root.findtext("productName") or "").strip()
        content_size_raw = (root.findtext("contentSize") or "0").strip()

        if result_code != "1" or not download_uri:
            hint = (
                "Samsung Galaxy Store's stub endpoint primarily serves Samsung apps and stub-approved packages. "
                "Verify the package ID or use Google Play / F-Droid for third-party apps."
                if "stub" in result_msg.lower()
                else "Check --device-model, --sdk, or --csc if this app targets a specific Galaxy device/region."
            )
            raise GrapkNotFoundError(
                f"Samsung Galaxy Store returned resultCode={result_code or 'unknown'} for {pkg}: "
                f"{result_msg or 'unavailable'}.",
                hint=hint,
            )

        try:
            content_size = int(content_size_raw) if content_size_raw else 0
        except ValueError:
            content_size = 0

        return {
            "package_id": pkg,
            "product_id": product_id or None,
            "name": product_name or pkg,
            "version_name": version_name or None,
            "version_code": version_code or None,
            "content_size": content_size,
            "download_uri": download_uri,
            "device_model": params["model"],
            "sdk": params["sdk"],
            "csc": params["csc"],
            "abi_type": params["abi_type"],
            "store_url": f"https://galaxystore.samsung.com/detail/{pkg}",
        }

    def info(self, package_id: str, **kwargs: Any) -> Dict[str, Any]:
        meta = self._query_stub(
            package_id,
            arch=kwargs.get("arch"),
            country=kwargs.get("country"),
            device_model=kwargs.get("device_model"),
            sdk=kwargs.get("sdk"),
            csc=kwargs.get("csc"),
        )
        return {
            "package_id": meta["package_id"],
            "name": meta["name"],
            "product_id": meta["product_id"],
            "developer": "Samsung Electronics / Galaxy Store",
            "version_name": meta["version_name"],
            "version_code": meta["version_code"],
            "content_size_bytes": meta["content_size"],
            "rating": None,
            "downloads": None,
            "store_url": meta["store_url"],
            "device_profile": {
                "model": meta["device_model"],
                "sdk": meta["sdk"],
                "csc": meta["csc"],
                "abi_type": meta["abi_type"],
            },
            "versions": [
                {
                    "version_name": meta["version_name"],
                    "version_code": meta["version_code"],
                }
            ],
            "metadata_note": (
                "Samsung Galaxy Store stub endpoint returns the latest version for the selected "
                f"device profile ({meta['device_model']}, SDK {meta['sdk']}, CSC {meta['csc']}); "
                "ratings and historical versions are unavailable."
            ),
        }

    def list_versions(self, package_id: str, **kwargs: Any) -> List[Dict[str, Any]]:
        meta = self._query_stub(
            package_id,
            arch=kwargs.get("arch"),
            country=kwargs.get("country"),
            device_model=kwargs.get("device_model"),
            sdk=kwargs.get("sdk"),
            csc=kwargs.get("csc"),
        )
        return [
            {
                "version_name": meta["version_name"],
                "version_code": meta["version_code"],
            }
        ]

    def download(
        self,
        package_id: str,
        *,
        output_dir: Path,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        requested_version = kwargs.get("version")
        meta = self._query_stub(
            package_id,
            arch=kwargs.get("arch"),
            country=kwargs.get("country"),
            device_model=kwargs.get("device_model"),
            sdk=kwargs.get("sdk"),
            csc=kwargs.get("csc"),
        )
        if requested_version and str(requested_version) not in (
            str(meta.get("version_code") or ""),
            str(meta.get("version_name") or ""),
        ):
            raise GrapkNotFoundError(
                f"Requested version {requested_version!r} is unavailable on Samsung Galaxy Store "
                f"(current available: {meta.get('version_name')} / {meta.get('version_code')}).",
                hint="Omit --version to download the latest available Galaxy Store build.",
            )

        ver_tag = meta.get("version_code") or meta.get("version_name") or "latest"
        dest_path = output_dir / f"{meta['package_id']}-{ver_tag}.apk"

        output_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".samsung_", suffix=".apk.tmp", dir=str(output_dir))
        os.close(fd)
        tmp_path = Path(tmp_name)

        try:
            self._download_binary(meta["download_uri"], tmp_path, int(kwargs.get("timeout") or 300))
            actual_size = tmp_path.stat().st_size if tmp_path.is_file() else 0
            if actual_size <= 0:
                raise GrapkIntegrityError(f"Downloaded APK for {meta['package_id']} is empty (0 bytes).")
            expected_size = meta["content_size"]
            if expected_size > 0 and actual_size != expected_size:
                raise GrapkIntegrityError(
                    f"Size mismatch for {dest_path.name}: Samsung Galaxy Store expected "
                    f"{expected_size} bytes, got {actual_size} bytes."
                )
            os.replace(tmp_path, dest_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

        return {
            "application_name": meta["name"],
            "version_name": meta["version_name"],
            "version_code": meta["version_code"],
            "expected_size": meta["content_size"],
            "apk_path": str(dest_path),
            "device_profile": {
                "model": meta["device_model"],
                "sdk": meta["sdk"],
                "csc": meta["csc"],
                "abi_type": meta["abi_type"],
            },
        }


class GrapkAdapter:
    """Extensible custom multi-source engine hosting built-in & user-added store providers."""

    def __init__(
        self,
        *,
        providers: Optional[Sequence[GrapkSourceProvider]] = None,
        text_fetcher: TextFetcher = default_fetch_text,
        file_downloader: BinaryDownloader = default_download_binary,
    ) -> None:
        self._providers: Dict[str, GrapkSourceProvider] = {}
        self._aliases: Dict[str, str] = {}

        initial = (
            list(providers)
            if providers is not None
            else [
                SamsungGalaxyStoreProvider(
                    text_fetcher=text_fetcher,
                    file_downloader=file_downloader,
                )
            ]
        )
        for provider in initial:
            self.register_provider(provider)

    def register_provider(self, provider: GrapkSourceProvider) -> None:
        """Register or replace a custom source provider."""
        sid = provider.source_id.strip().lower()
        self._providers[sid] = provider
        self._aliases[sid] = sid
        for alias in provider.aliases:
            key = alias.strip().lower()
            if key:
                self._aliases[key] = sid

    def supported_sources(self) -> Tuple[str, ...]:
        """Return canonical source IDs registered in GrapkAdapter."""
        return tuple(self._providers.keys())

    def source_aliases(self) -> Dict[str, str]:
        """Return mapping of alias -> canonical source_id for all registered providers."""
        return dict(self._aliases)

    def display_names(self) -> Dict[str, str]:
        """Return mapping of canonical source_id -> human display name."""
        return {sid: prov.display_name for sid, prov in self._providers.items()}

    def get_provider(self, source_id: str) -> GrapkSourceProvider:
        """Resolve a canonical ID or alias to its registered provider."""
        key = (source_id or "").strip().lower()
        canonical = self._aliases.get(key, key)
        if canonical not in self._providers:
            raise GrapkRoutingError(
                f"Custom source {source_id!r} is not registered in GrapkAdapter "
                f"(available: {', '.join(sorted(self._providers)) or 'none'})."
            )
        return self._providers[canonical]

    def match_url(self, url: str) -> Optional[Tuple[str, Optional[str]]]:
        """Match a store URL against registered custom providers and extract package ID."""
        parsed = urlparse(url)
        for sid, provider in self._providers.items():
            if provider.matches_url(parsed):
                pkg = provider.extract_package_from_url(parsed)
                return sid, pkg
        return None

    def search(self, query: str, *, source: str, limit: int = 10, **kwargs: Any) -> Dict[str, Any]:
        """Delegate keyword search to the target custom source provider."""
        clean_query = (query or "").strip()
        if not clean_query:
            raise GrapkValidationError("Search query cannot be empty.")
        provider = self.get_provider(source)
        return provider.search(clean_query, limit=limit, **kwargs)

    def info(self, package_id: str, *, source: str, **kwargs: Any) -> Dict[str, Any]:
        """Delegate app metadata lookup to the target custom source provider."""
        provider = self.get_provider(source)
        return provider.info(package_id, **kwargs)

    def list_versions(self, package_id: str, *, source: str, **kwargs: Any) -> List[Dict[str, Any]]:
        """Delegate version listing to the target custom source provider."""
        provider = self.get_provider(source)
        return provider.list_versions(package_id, **kwargs)

    def download(
        self,
        package_id: str,
        *,
        source: str,
        output_dir: Path,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Delegate artifact download to the target custom source provider."""
        provider = self.get_provider(source)
        return provider.download(package_id, output_dir=output_dir, **kwargs)


DEFAULT_GRAPK_ADAPTER = GrapkAdapter()
