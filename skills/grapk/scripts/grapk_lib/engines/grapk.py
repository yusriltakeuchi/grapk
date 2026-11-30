"""Extensible custom multi-source engine adapter (`GrapkAdapter`) for Grapk."""

from __future__ import annotations

import hashlib
import html as html_lib
import http.cookiejar
import json
import os
import re
import shutil
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import ParseResult, parse_qs, quote, unquote, urlencode, urljoin, urlparse

from .. import __version__
from ..models import (
    APKEEP_ARCH_MAP,
    GrapkExecutionError,
    GrapkIntegrityError,
    GrapkNotFoundError,
    GrapkRateLimitError,
    GrapkRoutingError,
    GrapkSecurityError,
    GrapkTransientError,
    GrapkValidationError,
    SOURCE_APK_COMBO,
    SOURCE_APK_MIRROR,
    SOURCE_APTOIDE,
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

DEFAULT_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

TextFetcher = Callable[[str, int], str]
BinaryDownloader = Callable[[str, Path, int], Path]


@dataclass
class WebResponse:
    """Captured HTTP response for cookie-aware custom providers."""

    status: int
    url: str
    headers: Dict[str, str]
    text: str


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def _lower_headers(raw_headers: Any) -> Dict[str, str]:
    if not raw_headers:
        return {}
    return {str(k).lower(): str(v) for k, v in raw_headers.items()}


def _is_cloudflare_challenge(status: int, headers: Dict[str, str], text: str) -> bool:
    low_text = (text or "").lower()
    if headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    if "challenges.cloudflare.com" in low_text:
        return True
    if "enable javascript and cookies to continue" in low_text:
        return True
    if status == 403 and "just a moment..." in low_text and "cloudflare" in headers.get("server", "").lower():
        return True
    return False


def _raise_if_cloudflare_blocked(source_name: str, url: str, status: int, headers: Dict[str, str], text: str) -> None:
    if _is_cloudflare_challenge(status, headers, text):
        raise GrapkExecutionError(
            f"{source_name} blocked the request with a Cloudflare anti-bot challenge (HTTP {status}). "
            "Automated challenge bypass is disabled.",
            hint=f"Open {url} manually in your browser, or use Google Play / F-Droid / APKCombo instead.",
        )


def _strip_tags(fragment: str) -> str:
    clean = re.sub(r"<[^>]+>", " ", fragment or "")
    return re.sub(r"\s+", " ", html_lib.unescape(clean)).strip()


def _extract_content_disposition_filename(headers: Dict[str, str]) -> Optional[str]:
    cd = headers.get("content-disposition") or ""
    if not cd:
        return None
    m_star = re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;\r\n]+)", cd)
    if m_star:
        name = Path(unquote(m_star.group(1).strip().strip('"\''))).name
        return name or None
    m = re.search(r'filename\s*=\s*"([^"]+)"|filename\s*=\s*([^;\r\n]+)', cd)
    if m:
        raw = (m.group(1) or m.group(2) or "").strip().strip('"\'')
        name = Path(raw).name
        return name or None
    return None


class WebClient:
    """Cookie-aware HTTPS client for custom store providers (no anti-bot bypass)."""

    def __init__(self, *, user_agent: str = DEFAULT_BROWSER_UA) -> None:
        self._user_agent = user_agent
        self._cookies = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self._cookies))
        self._no_redirect_opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._cookies),
            _NoRedirectHandler(),
        )

    def request(
        self,
        url: str,
        *,
        method: str = "GET",
        data: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
        follow_redirects: bool = True,
        timeout: int = 20,
        source_name: str = "Custom source",
    ) -> WebResponse:
        if not url.startswith("https://"):
            raise GrapkSecurityError(f"Refusing non-HTTPS custom source URL: {url}")

        req_headers = {
            "User-Agent": self._user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        if headers:
            req_headers.update(headers)

        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        opener = self._opener if follow_redirects else self._no_redirect_opener
        try:
            with opener.open(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                hdrs = _lower_headers(resp.headers)
                _raise_if_cloudflare_blocked(source_name, url, resp.status, hdrs, body)
                return WebResponse(status=resp.status, url=resp.geturl(), headers=hdrs, text=body)
        except urllib.error.HTTPError as exc:
            hdrs = _lower_headers(exc.headers)
            if not follow_redirects and exc.code in (301, 302, 303, 307, 308):
                return WebResponse(status=exc.code, url=hdrs.get("location", url), headers=hdrs, text="")
            body = exc.read().decode("utf-8", errors="replace")
            _raise_if_cloudflare_blocked(source_name, url, exc.code, hdrs, body)
            if exc.code == 429:
                raise GrapkRateLimitError(
                    f"{source_name} rate-limited the request (HTTP 429).",
                    hint="Wait before retrying.",
                ) from exc
            if exc.code == 404:
                raise GrapkNotFoundError(
                    f"Resource not found on {source_name} (HTTP 404): {url}."
                ) from exc
            raise GrapkTransientError(
                f"{source_name} returned HTTP {exc.code} for {url}: {exc.reason}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise GrapkTransientError(
                f"Network error contacting {source_name} ({url}): {exc}",
                hint="Check your internet connection and retry.",
            ) from exc

    def download_file(
        self,
        url: str,
        dest: Path,
        *,
        headers: Optional[Dict[str, str]] = None,
        timeout: int = 300,
        source_name: str = "Custom source",
    ) -> Tuple[Path, Dict[str, str]]:
        if not url.startswith("https://"):
            raise GrapkSecurityError(f"Refusing non-HTTPS APK download URL: {url}")

        dest.parent.mkdir(parents=True, exist_ok=True)
        req_headers = {"User-Agent": self._user_agent}
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(url, headers=req_headers)
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                hdrs = _lower_headers(resp.headers)
                with open(dest, "wb") as handle:
                    shutil.copyfileobj(resp, handle, length=1024 * 64)
                return dest, hdrs
        except urllib.error.HTTPError as exc:
            dest.unlink(missing_ok=True)
            hdrs = _lower_headers(exc.headers)
            body = exc.read(2048).decode("utf-8", errors="replace")
            _raise_if_cloudflare_blocked(source_name, url, exc.code, hdrs, body)
            if exc.code == 429:
                raise GrapkRateLimitError(f"{source_name} rate-limited the download (HTTP 429).") from exc
            if exc.code == 404:
                raise GrapkNotFoundError(f"Download URL returned HTTP 404 on {source_name}.") from exc
            raise GrapkTransientError(
                f"{source_name} failed download with HTTP {exc.code}: {exc.reason}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            dest.unlink(missing_ok=True)
            raise GrapkTransientError(
                f"Network error downloading from {source_name}: {exc}",
                hint="Check your internet connection and retry.",
            ) from exc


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

    def is_app_url(self, parsed_url: ParseResult) -> bool:
        """Return True if a matched URL targets an app/page rather than a bare homepage."""
        if self.extract_package_from_url(parsed_url):
            return True
        return bool([seg for seg in parsed_url.path.split("/") if seg])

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


class APKComboProvider(GrapkSourceProvider):
    """Provider for APKCombo (`https://apkcombo.com`) supporting search, metadata, and APK/XAPK download."""

    source_id = SOURCE_APK_COMBO
    display_name = "APKCombo"
    aliases = (SOURCE_APK_COMBO, "apkcombo", "apk_combo")
    url_hosts = ("apkcombo.com", "apkcombo.app")
    supports_search = True
    _BASE_URL = "https://apkcombo.com"

    def __init__(self, *, web_client: Optional[WebClient] = None) -> None:
        self._web = web_client or WebClient()

    def _normalize_app_url(self, target: str) -> str:
        clean = (target or "").strip()
        if clean.startswith(("http://", "https://")):
            parsed = urlparse(clean)
            path = parsed.path or "/"
            if "/download/" in path:
                return f"{self._BASE_URL}{path}"
            return f"{self._BASE_URL}{path.rstrip('/')}/download/apk"
        pkg = validate_package_id(clean)
        resp = self._web.request(f"{self._BASE_URL}/app/{pkg}/", source_name=self.display_name)
        canonical = resp.url.rstrip("/")
        if canonical.endswith("/download/apk"):
            return canonical
        return f"{canonical}/download/apk"

    def search(self, query: str, *, limit: int = 10, **kwargs: Any) -> Dict[str, Any]:
        clean_query = (query or "").strip()
        if not clean_query:
            raise GrapkValidationError("Search query cannot be empty.")
        url = f"{self._BASE_URL}/search/{quote(clean_query)}"
        resp = self._web.request(url, source_name=self.display_name)
        sec_match = re.search(r'<section class="akx-results"[^>]*>(.*?)</section>', resp.text, re.S)
        section_html = sec_match.group(1) if sec_match else resp.text

        results: List[Dict[str, Any]] = []
        seen = set()
        row_pattern = re.compile(
            r'<a\s+class="akx-row__t"\s+href="([^"]+/([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)/?)"[^>]*>(.*?)</a>',
            re.S,
        )
        for match in row_pattern.finditer(section_html):
            href, pkg, inner = match.groups()
            if pkg in seen:
                continue
            seen.add(pkg)
            name_m = re.search(r'<span\s+class="akx-row__n"[^>]*>(.*?)</span>', inner, re.S)
            meta_m = re.search(r'<span\s+class="akx-row__m"[^>]*>(.*?)</span>', inner, re.S)
            title = _strip_tags(name_m.group(1)) if name_m else pkg
            subtitle = _strip_tags(meta_m.group(1)) if meta_m else None
            store_url = href if href.startswith("https://") else urljoin(self._BASE_URL, href)
            results.append(
                {
                    "rank": len(results) + 1,
                    "title": title,
                    "package_id": pkg,
                    "developer": subtitle,
                    "store_url": store_url,
                }
            )
            if len(results) >= max(1, min(int(limit), 50)):
                break

        return {
            "supported": True,
            "source": self.source_id,
            "results": results,
            "discovery_method": "APKCombo web search (apkcombo.com)",
        }

    def _fetch_download_metadata(self, target: str) -> Dict[str, Any]:
        dl_page_url = self._normalize_app_url(target)
        resp = self._web.request(dl_page_url, source_name=self.display_name)
        html = resp.text

        token_m = re.search(r'name="soqplay_download_file"\s+value="([^"]+)"', html)
        if not token_m:
            raise GrapkNotFoundError(
                f"No downloadable APK/XAPK form found on APKCombo for {target!r}.",
                hint="Verify the package ID exists on apkcombo.com.",
            )

        pkg_m = re.search(r"/([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)/download", urlparse(resp.url).path)
        pkg = pkg_m.group(1) if pkg_m else (target if PACKAGE_ID_RE.match(target) else "unknown.package")

        name_block = re.search(r'<span\s+id="ak-dlrow-name">(.*?)</span>', html, re.S)
        ver_m = re.search(r"<bdi[^>]*>(.*?)</bdi>", name_block.group(1), re.S) if name_block else None
        version_name = _strip_tags(ver_m.group(1)) if ver_m else None
        app_name = pkg
        if name_block:
            raw_title = re.sub(r"<bdi[^>]*>.*?</bdi>", "", name_block.group(1), flags=re.S)
            cleaned_title = _strip_tags(raw_title)
            if cleaned_title:
                app_name = cleaned_title

        badge_m = re.search(r'<span\s+class="ak-badge">([^<]+)</span>', html)
        pkg_format = _strip_tags(badge_m.group(1)).upper() if badge_m else "APK"

        arch_m = re.search(r'<p\s+class="ak-dlpanel__arch"[^>]*>(.*?)</p>', html, re.S)
        archs = [a.strip() for a in _strip_tags(arch_m.group(1)).split(",") if a.strip()] if arch_m else []

        meta_bdis = re.findall(r'<(?:div|span)\s+class="ak-dlrow__m"[^>]*>(.*?)</(?:div|span)>', html, re.S)
        size_text = None
        min_android = None
        if meta_bdis:
            bdis = [_strip_tags(b) for b in re.findall(r"<bdi[^>]*>(.*?)</bdi>", meta_bdis[0], re.S)]
            if bdis:
                size_text = bdis[0]
            if len(bdis) > 1:
                min_android = bdis[1]

        return {
            "package_id": pkg,
            "name": app_name,
            "version_name": version_name,
            "version_code": None,
            "package_format": pkg_format,
            "architectures": archs,
            "size_text": size_text,
            "min_android": min_android,
            "download_page_url": resp.url,
            "form_token": token_m.group(1),
            "store_url": resp.url.rsplit("/download/", 1)[0] + "/",
        }

    def info(self, package_id: str, **kwargs: Any) -> Dict[str, Any]:
        meta = self._fetch_download_metadata(package_id)
        return {
            "package_id": meta["package_id"],
            "name": meta["name"],
            "developer": None,
            "version_name": meta["version_name"],
            "version_code": None,
            "package_format": meta["package_format"],
            "architectures": meta["architectures"],
            "size_text": meta["size_text"],
            "min_android": meta["min_android"],
            "rating": None,
            "downloads": None,
            "store_url": meta["store_url"],
            "versions": [{"version_name": meta["version_name"], "version_code": None}]
            if meta["version_name"]
            else [],
            "metadata_note": (
                f"APKCombo provides the latest {meta['package_format']} build ({meta['size_text'] or 'unknown size'}) "
                "without publisher digest verification."
            ),
        }

    def list_versions(self, package_id: str, **kwargs: Any) -> List[Dict[str, Any]]:
        meta = self._fetch_download_metadata(package_id)
        if not meta["version_name"]:
            return []
        return [{"version_name": meta["version_name"], "version_code": None}]

    def download(self, package_id: str, *, output_dir: Path, **kwargs: Any) -> Dict[str, Any]:
        arch = kwargs.get("arch")
        if arch:
            norm_arch = arch.strip().lower()
            if norm_arch == "tv":
                raise GrapkValidationError(
                    "Architecture 'tv' is a Google Play/goopdl device profile and is not supported by APKCombo.",
                    hint="Use arm64, armv7, x86, or x86_64.",
                )
            if norm_arch not in APKEEP_ARCH_MAP:
                raise GrapkValidationError(f"Unsupported architecture {arch!r} for APKCombo.")

        meta = self._fetch_download_metadata(package_id)
        requested_version = kwargs.get("version")
        if requested_version and meta["version_name"] and str(requested_version) != str(meta["version_name"]):
            raise GrapkNotFoundError(
                f"Requested version {requested_version!r} is unavailable on APKCombo "
                f"(current available: {meta['version_name']}).",
                hint="Omit --version to download the current APKCombo release.",
            )

        if arch and meta["architectures"]:
            wanted_abi = APKEEP_ARCH_MAP[arch.strip().lower()]
            avail_low = [a.lower() for a in meta["architectures"]]
            if wanted_abi not in avail_low and "universal" not in avail_low and "noarch" not in avail_low:
                raise GrapkNotFoundError(
                    f"APKCombo build for {meta['package_id']} does not list ABI '{wanted_abi}' "
                    f"(available: {', '.join(meta['architectures'])})."
                )

        post_data = urlencode({"soqplay_download_file": meta["form_token"]}).encode("utf-8")
        post_resp = self._web.request(
            meta["download_page_url"],
            method="POST",
            data=post_data,
            headers={
                "Referer": meta["download_page_url"],
                "Content-Type": "application/x-www-form-urlencoded",
            },
            follow_redirects=False,
            source_name=self.display_name,
        )
        redirect_url = post_resp.headers.get("location") or (
            post_resp.url if post_resp.status in (301, 302, 303, 307, 308) else ""
        )
        if not redirect_url:
            raise GrapkExecutionError(
                f"APKCombo did not return a download redirect for {meta['package_id']} (HTTP {post_resp.status})."
            )
        final_url = urljoin(meta["download_page_url"], redirect_url)

        output_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".apkcombo_", suffix=".tmp", dir=str(output_dir))
        os.close(fd)
        tmp_path = Path(tmp_name)

        try:
            _, dl_headers = self._web.download_file(
                final_url,
                tmp_path,
                headers={"Referer": meta["download_page_url"]},
                timeout=int(kwargs.get("timeout") or 300),
                source_name=self.display_name,
            )
            actual_size = tmp_path.stat().st_size if tmp_path.is_file() else 0
            if actual_size <= 0:
                raise GrapkIntegrityError(f"Downloaded file from APKCombo for {meta['package_id']} is empty (0 bytes).")
            expected_len_raw = dl_headers.get("content-length")
            if expected_len_raw and expected_len_raw.isdigit():
                expected_len = int(expected_len_raw)
                if expected_len > 0 and actual_size != expected_len:
                    raise GrapkIntegrityError(
                        f"Incomplete APKCombo download for {meta['package_id']}: "
                        f"expected {expected_len} bytes, got {actual_size} bytes."
                    )

            cd_name = _extract_content_disposition_filename(dl_headers)
            default_ext = "xapk" if meta["package_format"] == "XAPK" else "apk"
            ver_tag = meta["version_name"] or "latest"
            safe_name = cd_name or f"{meta['package_id']}-{ver_tag}.{default_ext}"
            dest_path = output_dir / Path(safe_name).name
            os.replace(tmp_path, dest_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

        return {
            "application_name": meta["name"],
            "version_name": meta["version_name"],
            "version_code": None,
            "package_format": meta["package_format"],
            "apk_path": str(dest_path),
        }


class APKMirrorProvider(GrapkSourceProvider):
    """Clean-room APKMirror provider (`https://www.apkmirror.com`) honoring Cloudflare anti-bot gates."""

    source_id = SOURCE_APK_MIRROR
    display_name = "APKMirror"
    aliases = (SOURCE_APK_MIRROR, "apkmirror", "apk_mirror")
    url_hosts = ("www.apkmirror.com", "apkmirror.com")
    supports_search = True
    _BASE_URL = "https://www.apkmirror.com"

    def __init__(self, *, web_client: Optional[WebClient] = None) -> None:
        self._web = web_client or WebClient()

    def extract_package_from_url(self, parsed_url: ParseResult) -> Optional[str]:
        # APKMirror URLs generally use /apk/<org>/<repo>/ slugs rather than reverse-domain package IDs.
        return super().extract_package_from_url(parsed_url)

    def _with_base(self, endpoint: str) -> str:
        if endpoint.startswith(("http://", "https://")):
            return endpoint
        return urljoin(self._BASE_URL, endpoint)

    def search(self, query: str, *, limit: int = 10, **kwargs: Any) -> Dict[str, Any]:
        clean_query = (query or "").strip()
        if not clean_query:
            raise GrapkValidationError("Search query cannot be empty.")
        url = f"{self._BASE_URL}/?post_type=app_release&searchtype=app&s={quote(clean_query)}"
        resp = self._web.request(url, source_name=self.display_name)
        results = self._extract_search_results(resp.text, limit=limit)
        return {
            "supported": True,
            "source": self.source_id,
            "results": results,
            "discovery_method": "APKMirror app search (apkmirror.com)",
        }

    def _extract_search_results(self, html: str, *, limit: int = 10) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        seen = set()
        pattern = re.compile(
            r'<a[^>]+class="[^"]*fontBlack[^"]*"[^>]+href="(/apk/[^"]+)"[^>]*>(.*?)</a>',
            re.S,
        )
        for match in pattern.finditer(html):
            href, raw_title = match.groups()
            parts = [p for p in href.split("/") if p]
            if len(parts) < 3 or parts[0] != "apk":
                continue
            repo_path = f"/apk/{parts[1]}/{parts[2]}/"
            if repo_path in seen:
                continue
            seen.add(repo_path)
            results.append(
                {
                    "rank": len(results) + 1,
                    "title": _strip_tags(raw_title),
                    "package_id": None,
                    "repo_slug": f"{parts[1]}/{parts[2]}",
                    "store_url": self._with_base(repo_path),
                }
            )
            if len(results) >= max(1, min(int(limit), 50)):
                break
        return results

    def _resolve_repo_url(self, target: str) -> str:
        clean = (target or "").strip()
        if clean.startswith(("http://", "https://")):
            return clean
        pkg = validate_package_id(clean)
        search_res = self.search(pkg, limit=5)
        items = search_res.get("results") or []
        if not items:
            raise GrapkNotFoundError(
                f"Could not find {pkg!r} on APKMirror.",
                hint="Pass the full https://www.apkmirror.com/apk/<org>/<repo>/ URL if search returns no match.",
            )
        return str(items[0]["store_url"])

    def _extract_versions(self, html: str) -> List[Dict[str, Any]]:
        anchor_idx = html.find('name="all_versions"')
        if anchor_idx == -1:
            anchor_idx = html.find("all_versions")
        chunk = html[anchor_idx:] if anchor_idx != -1 else html
        versions: List[Dict[str, Any]] = []
        seen = set()
        for match in re.finditer(
            r'<a[^>]+class="[^"]*fontBlack[^"]*"[^>]+href="(/apk/[^"]+-release/)"[^>]*>(.*?)</a>',
            chunk,
            re.S,
        ):
            href, raw_name = match.groups()
            if href in seen:
                continue
            seen.add(href)
            name = _strip_tags(raw_name)
            if name:
                versions.append(
                    {
                        "version_name": name,
                        "version_code": None,
                        "url": self._with_base(href),
                    }
                )
        if not versions:
            raise GrapkNotFoundError("Could not find any versions on APKMirror page.")
        return versions

    def _extract_variants(self, html: str) -> List[Dict[str, Any]]:
        table_idx = html.find("variants-table")
        chunk = html[table_idx:] if table_idx != -1 else html
        sec_end = chunk.find("</section>")
        if sec_end != -1:
            chunk = chunk[:sec_end]
        rows = re.split(r'<div[^>]+class="[^"]*table-row[^"]*"[^>]*>', chunk)[1:]
        variants: List[Dict[str, Any]] = []
        for row in rows[1:] if len(rows) > 1 else rows:
            cells = re.findall(r'<div[^>]+class="[^"]*table-cell[^"]*"[^>]*>(.*?)</div>', row, re.S)
            if len(cells) < 4:
                continue
            href_m = re.search(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', cells[0], re.S)
            if not href_m:
                continue
            href, ver_raw = href_m.groups()
            badge_m = re.search(r"<span[^>]*>(.*?)</span>", cells[0], re.S)
            badge_text = _strip_tags(badge_m.group(1)).upper() if badge_m else ""
            v_type = "bundle" if "BUNDLE" in badge_text else ("apk" if "APK" in badge_text else "unknown")
            arch_text = _strip_tags(cells[1]).lower()
            arch_parts = [p.strip() for p in arch_text.split("+") if p.strip()] or [arch_text]
            for arch_item in arch_parts:
                variants.append(
                    {
                        "version": _strip_tags(ver_raw),
                        "type": v_type,
                        "arch": arch_item,
                        "min_android": _strip_tags(cells[2]),
                        "dpi": _strip_tags(cells[3]),
                        "url": self._with_base(href),
                    }
                )
        return variants

    def _select_variant(self, variants: List[Dict[str, Any]], *, arch: Optional[str] = None) -> Dict[str, Any]:
        if not variants:
            raise GrapkNotFoundError("No downloadable variants found on APKMirror release page.")
        wanted = APKEEP_ARCH_MAP.get((arch or "arm64").strip().lower(), "arm64-v8a")
        is_univ = lambda v: v["arch"] in ("universal", "noarch")
        matching = [v for v in variants if v["arch"] == wanted]
        if not matching:
            matching = [v for v in variants if is_univ(v)] or variants
        apks = [v for v in matching if v["type"] == "apk"]
        pool = apks or matching
        nodpi = [v for v in pool if "nodpi" in v["dpi"].lower()]
        return (nodpi or pool)[0]

    def _extract_redirect_download_url(self, html: str) -> str:
        m = re.search(r'<a[^>]+class="[^"]*downloadButton[^"]*"[^>]+href="([^"]+)"', html, re.S)
        if not m:
            m = re.search(r'<a[^>]+href="([^"]+)"[^>]+class="[^"]*downloadButton[^"]*"', html, re.S)
        if not m:
            raise GrapkNotFoundError("Could not find APKMirror downloadButton link on variant page.")
        return self._with_base(html_lib.unescape(m.group(1)))

    def _extract_final_download_url(self, html: str) -> str:
        card_m = re.search(r'class="[^"]*card-with-tabs[^"]*"(.*?)</section>', html, re.S)
        scope = card_m.group(1) if card_m else html
        m = re.search(r'<a[^>]+href="([^"]*download\.php[^"]*)"', scope, re.S)
        if not m:
            m = re.search(r'class="[^"]*card-with-tabs[^"]*"[^>]*>.*?<a[^>]+href="([^"]+)"', html, re.S)
        if not m:
            raise GrapkNotFoundError("Could not find final APKMirror download link.")
        return self._with_base(html_lib.unescape(m.group(1)))

    def info(self, package_id: str, **kwargs: Any) -> Dict[str, Any]:
        repo_url = self._resolve_repo_url(package_id)
        resp = self._web.request(repo_url, source_name=self.display_name)
        versions = self._extract_versions(resp.text)
        top = versions[0]
        return {
            "package_id": package_id if PACKAGE_ID_RE.match(package_id) else None,
            "name": top["version_name"],
            "developer": None,
            "version_name": top["version_name"],
            "version_code": None,
            "rating": None,
            "downloads": None,
            "store_url": repo_url,
            "versions": [{"version_name": v["version_name"], "version_code": None} for v in versions],
            "metadata_note": "APKMirror provides release/variant listings without Google Play digest verification.",
        }

    def list_versions(self, package_id: str, **kwargs: Any) -> List[Dict[str, Any]]:
        repo_url = self._resolve_repo_url(package_id)
        resp = self._web.request(repo_url, source_name=self.display_name)
        versions = self._extract_versions(resp.text)
        return [{"version_name": v["version_name"], "version_code": None} for v in versions]

    def download(self, package_id: str, *, output_dir: Path, **kwargs: Any) -> Dict[str, Any]:
        arch = kwargs.get("arch")
        if arch and arch.strip().lower() == "tv":
            raise GrapkValidationError(
                "Architecture 'tv' is a Google Play/goopdl device profile and is not supported by APKMirror."
            )

        repo_url = self._resolve_repo_url(package_id)
        if "-release/" in repo_url and "/apk/" in repo_url:
            variants_url = repo_url
            selected_ver_name = package_id
        else:
            repo_resp = self._web.request(repo_url, source_name=self.display_name)
            versions = self._extract_versions(repo_resp.text)
            requested_version = kwargs.get("version")
            if requested_version:
                match_ver = next(
                    (v for v in versions if str(requested_version).lower() in v["version_name"].lower()),
                    None,
                )
                if not match_ver:
                    raise GrapkNotFoundError(
                        f"Version {requested_version!r} was not found on APKMirror ({repo_url})."
                    )
                selected = match_ver
            else:
                stable = [
                    v for v in versions
                    if "alpha" not in v["version_name"].lower() and "beta" not in v["version_name"].lower()
                ]
                selected = (stable or versions)[0]
            variants_url = selected["url"]
            selected_ver_name = selected["version_name"]

        var_resp = self._web.request(variants_url, follow_redirects=False, source_name=self.display_name)
        if var_resp.status in (301, 302, 303, 307, 308) and var_resp.headers.get("location"):
            variant_page_url = self._with_base(var_resp.headers["location"])
        else:
            variants = self._extract_variants(var_resp.text)
            chosen = self._select_variant(variants, arch=arch)
            variant_page_url = chosen["url"]

        dl_btn_resp = self._web.request(variant_page_url, source_name=self.display_name)
        redirect_dl_url = self._extract_redirect_download_url(dl_btn_resp.text)
        final_page_resp = self._web.request(redirect_dl_url, source_name=self.display_name)
        final_file_url = self._extract_final_download_url(final_page_resp.text)

        output_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".apkmirror_", suffix=".tmp", dir=str(output_dir))
        os.close(fd)
        tmp_path = Path(tmp_name)

        try:
            _, dl_headers = self._web.download_file(
                final_file_url,
                tmp_path,
                headers={"Referer": redirect_dl_url},
                timeout=int(kwargs.get("timeout") or 300),
                source_name=self.display_name,
            )
            actual_size = tmp_path.stat().st_size if tmp_path.is_file() else 0
            if actual_size <= 0:
                raise GrapkIntegrityError("Downloaded file from APKMirror is empty (0 bytes).")
            expected_len_raw = dl_headers.get("content-length")
            if expected_len_raw and expected_len_raw.isdigit():
                expected_len = int(expected_len_raw)
                if expected_len > 0 and actual_size != expected_len:
                    raise GrapkIntegrityError(
                        f"Incomplete APKMirror download: expected {expected_len} bytes, got {actual_size} bytes."
                    )

            cd_name = _extract_content_disposition_filename(dl_headers)
            fallback_base = re.sub(r"[^A-Za-z0-9._\-]+", "_", selected_ver_name).strip("._-") or "apkmirror_app"
            dest_path = output_dir / Path(cd_name or f"{fallback_base}.apk").name
            os.replace(tmp_path, dest_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

        return {
            "application_name": selected_ver_name,
            "version_name": selected_ver_name,
            "version_code": None,
            "apk_path": str(dest_path),
        }


class AptoideProvider(GrapkSourceProvider):
    """Provider for Aptoide (`https://en.aptoide.com`) via Aptoide JSON APIs."""

    source_id = SOURCE_APTOIDE
    display_name = "Aptoide"
    aliases = (SOURCE_APTOIDE, "aptoide-store", "aptoide_store")
    url_hosts = ("aptoide.com",)
    supports_search = True
    _WS75_BASE = "https://ws75.aptoide.com/api/7"
    _WEB_CACHE_SEARCH_URL = "https://web-api-cache.aptoide.com/search"
    _WEBSERVICES3_URL = "https://webservices.aptoide.com/webservices/3/getApkInfo"
    _NON_APP_SUBDOMAINS = frozenset({"www", "en", "m", "webservices", "ws2", "ws75", "pool"})

    def __init__(self, *, web_client: Optional[WebClient] = None) -> None:
        self._web = web_client or WebClient()

    def _extract_subdomain_uname(self, parsed_url: ParseResult) -> Optional[str]:
        host = (parsed_url.netloc or "").lower().split(":")[0]
        if not host.endswith(".aptoide.com"):
            return None
        labels = host.split(".")
        if len(labels) < 3:
            return None
        first = labels[0]
        if not first or first in self._NON_APP_SUBDOMAINS:
            return None
        return first

    def extract_package_from_url(self, parsed_url: ParseResult) -> Optional[str]:
        qs = parse_qs(parsed_url.query)
        for key in ("package_name", "package", "appId", "id"):
            vals = qs.get(key) or []
            if vals and PACKAGE_ID_RE.match(vals[0].strip()):
                return vals[0].strip()
        return super().extract_package_from_url(parsed_url)

    def is_app_url(self, parsed_url: ParseResult) -> bool:
        if super().is_app_url(parsed_url):
            return True
        qs = parse_qs(parsed_url.query)
        app_ids = qs.get("app_id") or []
        if app_ids and app_ids[0].strip().isdigit():
            return True
        return self._extract_subdomain_uname(parsed_url) is not None

    def _request_json(self, url: str) -> Dict[str, Any]:
        resp = self._web.request(
            url,
            headers={"Accept": "application/json, text/plain, */*"},
            source_name=self.display_name,
        )
        try:
            payload = json.loads(resp.text)
        except json.JSONDecodeError as exc:
            raise GrapkTransientError(
                f"{self.display_name} returned invalid JSON from {url}."
            ) from exc
        if not isinstance(payload, dict):
            raise GrapkTransientError(
                f"{self.display_name} returned unexpected payload format from {url}."
            )
        return payload

    def _get_meta(self, *, package_id: Optional[str] = None, app_id: Optional[int] = None) -> Dict[str, Any]:
        if app_id is not None:
            params = urlencode({"app_id": str(app_id)})
        elif package_id is not None:
            params = urlencode({"package_name": validate_package_id(package_id)})
        else:
            raise GrapkValidationError("Aptoide metadata lookup requires a package ID or app_id.")

        payload = self._request_json(f"{self._WS75_BASE}/app/getMeta?{params}")
        status = str(payload.get("info", {}).get("status") or "").upper()
        data = payload.get("data")
        if status == "FAIL" or not isinstance(data, dict):
            errors = payload.get("errors") or []
            desc = errors[0].get("description") if errors and isinstance(errors[0], dict) else "Application not found"
            raise GrapkNotFoundError(f"Aptoide lookup failed: {desc}.")
        return data

    def _get_apk_info_v3(self, app_id: int) -> Dict[str, Any]:
        payload = self._request_json(f"{self._WEBSERVICES3_URL}/id:{int(app_id)}/json")
        apk = payload.get("apk")
        if str(payload.get("status") or "").upper() != "OK" or not isinstance(apk, dict):
            return {}
        return apk

    def _resolve_target(self, target: str) -> Dict[str, Any]:
        clean = (target or "").strip()
        if not clean:
            raise GrapkValidationError("Target package ID or Aptoide URL cannot be empty.")

        if clean.startswith(("http://", "https://")):
            parsed = urlparse(clean)
            pkg = self.extract_package_from_url(parsed)
            if pkg:
                return self._get_meta(package_id=pkg)

            qs = parse_qs(parsed.query)
            app_ids = qs.get("app_id") or []
            if app_ids and app_ids[0].strip().isdigit():
                return self._get_meta(app_id=int(app_ids[0].strip()))

            uname = self._extract_subdomain_uname(parsed)
            if uname:
                search_res = self._search_raw(uname, limit=10)
                match = next(
                    (
                        item
                        for item in search_res
                        if str(item.get("uname") or "").strip().lower() == uname.lower()
                    ),
                    None,
                )
                chosen = match or (search_res[0] if len(search_res) == 1 else None)
                if chosen and chosen.get("id"):
                    return self._get_meta(app_id=int(chosen["id"]))
                if chosen and chosen.get("package"):
                    return self._get_meta(package_id=str(chosen["package"]))

            raise GrapkValidationError(
                f"Could not extract an Aptoide package ID or app_id from URL: {clean}",
                hint="Provide an Android package ID (e.g. org.fdroid.fdroid) or an Aptoide app URL with ?app_id=...",
            )

        return self._get_meta(package_id=validate_package_id(clean))

    def _search_raw(self, query: str, *, limit: int = 10) -> List[Dict[str, Any]]:
        capped = max(1, min(int(limit), 50))
        url = f"{self._WS75_BASE}/apps/search?{urlencode({'query': query, 'limit': capped})}"
        payload = self._request_json(url)
        items = payload.get("datalist", {}).get("list") or []
        if not items:
            fallback_url = f"{self._WEB_CACHE_SEARCH_URL}?{urlencode({'query': query, 'limit': capped})}"
            try:
                fb_payload = self._request_json(fallback_url)
                items = fb_payload.get("datalist", {}).get("list") or []
            except GrapkExecutionError:
                items = []
        return [item for item in items if isinstance(item, dict)][:capped]

    def search(self, query: str, *, limit: int = 10, **kwargs: Any) -> Dict[str, Any]:
        clean_query = (query or "").strip()
        if not clean_query:
            raise GrapkValidationError("Search query cannot be empty.")

        items = self._search_raw(clean_query, limit=limit)
        results: List[Dict[str, Any]] = []
        for idx, item in enumerate(items, start=1):
            pkg = item.get("package")
            if not pkg:
                continue
            file_info = item.get("file") if isinstance(item.get("file"), dict) else {}
            store_info = item.get("store") if isinstance(item.get("store"), dict) else {}
            dev_info = item.get("developer") if isinstance(item.get("developer"), dict) else {}
            malware_info = file_info.get("malware") if isinstance(file_info.get("malware"), dict) else {}
            uname = item.get("uname")
            app_id = item.get("id")
            store_name = store_info.get("name")
            if uname and app_id and store_name:
                store_url = f"https://{uname}.en.aptoide.com/?store_name={quote(str(store_name))}&app_id={app_id}"
            elif uname:
                store_url = f"https://{uname}.en.aptoide.com/app"
            else:
                store_url = f"https://en.aptoide.com/search?query={quote(str(pkg))}"
            results.append(
                {
                    "rank": idx,
                    "title": item.get("name") or pkg,
                    "package_id": pkg,
                    "developer": dev_info.get("name") or store_name,
                    "version_name": file_info.get("vername"),
                    "version_code": str(file_info["vercode"]) if file_info.get("vercode") is not None else None,
                    "filesize": file_info.get("filesize") or item.get("size"),
                    "store": store_name,
                    "malware_rank": malware_info.get("rank"),
                    "app_id": app_id,
                    "store_url": store_url,
                }
            )

        return {
            "supported": True,
            "source": self.source_id,
            "results": results,
            "discovery_method": "Aptoide webservices API v7 (ws75.aptoide.com)",
        }

    def _fetch_versions_raw(self, package_id: str, *, limit: int = 30) -> List[Dict[str, Any]]:
        capped = max(1, min(int(limit), 100))
        url = f"{self._WS75_BASE}/app/getVersions?{urlencode({'package_name': package_id, 'limit': capped})}"
        try:
            payload = self._request_json(url)
        except GrapkNotFoundError:
            return []
        raw_list = payload.get("list") or []
        return [item for item in raw_list if isinstance(item, dict)]

    @staticmethod
    def _normalize_abi_list(cpus: Any) -> List[str]:
        if not isinstance(cpus, list):
            return []
        normalized: List[str] = []
        for entry in cpus:
            val = str(entry or "").strip().lower().replace("x86-64", "x86_64")
            if val:
                normalized.append(val)
        return normalized

    @staticmethod
    def _version_entry(item: Dict[str, Any]) -> Dict[str, Any]:
        file_info = item.get("file") if isinstance(item.get("file"), dict) else {}
        store_info = item.get("store") if isinstance(item.get("store"), dict) else {}
        malware_info = file_info.get("malware") if isinstance(file_info.get("malware"), dict) else {}
        hardware_info = file_info.get("hardware") if isinstance(file_info.get("hardware"), dict) else {}
        return {
            "app_id": item.get("id"),
            "version_name": str(file_info.get("vername") or ""),
            "version_code": str(file_info["vercode"]) if file_info.get("vercode") is not None else None,
            "filesize": file_info.get("filesize") or item.get("size"),
            "md5sum": file_info.get("md5sum"),
            "store": store_info.get("name"),
            "malware_rank": malware_info.get("rank"),
            "cpus": AptoideProvider._normalize_abi_list(hardware_info.get("cpus")),
        }

    def info(self, package_id: str, **kwargs: Any) -> Dict[str, Any]:
        meta = self._resolve_target(package_id)
        pkg = str(meta.get("package") or "")
        file_info = meta.get("file") if isinstance(meta.get("file"), dict) else {}
        dev_info = meta.get("developer") if isinstance(meta.get("developer"), dict) else {}
        store_info = meta.get("store") if isinstance(meta.get("store"), dict) else {}
        stats_info = meta.get("stats") if isinstance(meta.get("stats"), dict) else {}
        prating = stats_info.get("prating") if isinstance(stats_info.get("prating"), dict) else {}
        rating = stats_info.get("rating") if isinstance(stats_info.get("rating"), dict) else {}
        malware_info = file_info.get("malware") if isinstance(file_info.get("malware"), dict) else {}
        sig_info = file_info.get("signature") if isinstance(file_info.get("signature"), dict) else {}
        urls_info = meta.get("urls") if isinstance(meta.get("urls"), dict) else {}

        versions_raw = self._fetch_versions_raw(pkg) if pkg else []
        versions = [self._version_entry(v) for v in versions_raw]
        if not versions:
            versions = [self._version_entry(meta)]

        rating_avg = prating.get("avg") if prating.get("avg") not in (None, 0) else rating.get("avg")
        downloads = stats_info.get("pdownloads") if stats_info.get("pdownloads") is not None else stats_info.get("downloads")
        malware_rank = str(malware_info.get("rank") or "UNKNOWN")

        return {
            "package_id": pkg or None,
            "name": meta.get("name") or pkg,
            "app_id": meta.get("id"),
            "developer": dev_info.get("name") or store_info.get("name"),
            "store_name": store_info.get("name"),
            "version_name": file_info.get("vername"),
            "version_code": str(file_info["vercode"]) if file_info.get("vercode") is not None else None,
            "content_size_bytes": file_info.get("filesize") or meta.get("size"),
            "md5sum": file_info.get("md5sum"),
            "signature_sha1": sig_info.get("sha1"),
            "malware_rank": malware_rank,
            "rating": rating_avg,
            "downloads": downloads,
            "store_url": urls_info.get("w") or (f"https://{meta['uname']}.en.aptoide.com/app" if meta.get("uname") else None),
            "versions": versions,
            "metadata_note": (
                f"Aptoide store={store_info.get('name') or 'unknown'}, "
                f"malware.rank={malware_rank}, md5sum={file_info.get('md5sum') or 'unavailable'}."
            ),
        }

    def list_versions(self, package_id: str, **kwargs: Any) -> List[Dict[str, Any]]:
        meta = self._resolve_target(package_id)
        pkg = str(meta.get("package") or "")
        versions_raw = self._fetch_versions_raw(pkg) if pkg else []
        if not versions_raw:
            return [self._version_entry(meta)]
        return [self._version_entry(v) for v in versions_raw]

    @staticmethod
    def _compute_md5(path: Path) -> str:
        digest = hashlib.md5()
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(1024 * 64)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    def _select_meta_for_download(
        self,
        meta: Dict[str, Any],
        *,
        requested_version: Optional[str],
        arch: Optional[str],
    ) -> Tuple[Dict[str, Any], List[str]]:
        warnings: List[str] = []
        pkg = str(meta.get("package") or "")

        if requested_version:
            req_clean = str(requested_version).strip()
            current_file = meta.get("file") if isinstance(meta.get("file"), dict) else {}
            if req_clean in (str(current_file.get("vername") or ""), str(current_file.get("vercode") or "")):
                selected_meta = meta
            else:
                versions = self._fetch_versions_raw(pkg, limit=50) if pkg else []
                match = next(
                    (
                        item
                        for item in versions
                        if req_clean in (
                            str((item.get("file") or {}).get("vername") or ""),
                            str((item.get("file") or {}).get("vercode") or ""),
                        )
                    ),
                    None,
                )
                if not match or not match.get("id"):
                    raise GrapkNotFoundError(
                        f"Requested version {requested_version!r} was not found on Aptoide for {pkg or meta.get('name')}."
                    )
                selected_meta = self._get_meta(app_id=int(match["id"]))
        else:
            selected_meta = meta

        if arch:
            eff_arch = validate_arch(arch)
            if eff_arch == "tv":
                raise GrapkValidationError(
                    "Architecture 'tv' is a Google Play/goopdl device profile and is not supported by Aptoide.",
                    hint="Use arm64, armv7, x86, or x86_64.",
                )
            desired_abi = APKEEP_ARCH_MAP.get(eff_arch, eff_arch)
            sel_file = selected_meta.get("file") if isinstance(selected_meta.get("file"), dict) else {}
            cpus = self._normalize_abi_list((sel_file.get("hardware") or {}).get("cpus"))
            if cpus and desired_abi not in cpus:
                if not requested_version and pkg:
                    versions = self._fetch_versions_raw(pkg, limit=30)
                    abi_match = next(
                        (
                            item
                            for item in versions
                            if item.get("id")
                            and (
                                not self._normalize_abi_list(
                                    ((item.get("file") or {}).get("hardware") or {}).get("cpus")
                                )
                                or desired_abi
                                in self._normalize_abi_list(
                                    ((item.get("file") or {}).get("hardware") or {}).get("cpus")
                                )
                            )
                        ),
                        None,
                    )
                    if abi_match and int(abi_match["id"]) != int(selected_meta.get("id") or 0):
                        selected_meta = self._get_meta(app_id=int(abi_match["id"]))
                        sel_file = selected_meta.get("file") if isinstance(selected_meta.get("file"), dict) else {}
                        cpus = self._normalize_abi_list((sel_file.get("hardware") or {}).get("cpus"))
                if cpus and desired_abi not in cpus:
                    warnings.append(
                        f"Aptoide build advertises ABI(s) {', '.join(cpus)} (requested {desired_abi}); "
                        "downloaded the available Aptoide build."
                    )

        return selected_meta, warnings

    def download(
        self,
        package_id: str,
        *,
        output_dir: Path,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        arch = kwargs.get("arch")
        requested_version = kwargs.get("version")
        base_meta = self._resolve_target(package_id)
        meta, warnings = self._select_meta_for_download(
            base_meta,
            requested_version=requested_version,
            arch=arch,
        )

        pkg = str(meta.get("package") or "aptoide.app")
        app_id = meta.get("id")
        file_info = meta.get("file") if isinstance(meta.get("file"), dict) else {}
        store_info = meta.get("store") if isinstance(meta.get("store"), dict) else {}
        malware_info = file_info.get("malware") if isinstance(file_info.get("malware"), dict) else {}
        malware_rank = str(malware_info.get("rank") or "UNKNOWN").upper()

        if malware_rank in ("WARNING", "CRITICAL"):
            warnings.append(
                f"Aptoide malware scan flagged {pkg} ({store_info.get('name') or 'unknown store'}) as {malware_rank}. "
                "Verify the APK signing certificate carefully before installing."
            )
        elif malware_rank != "TRUSTED":
            warnings.append(
                f"Aptoide malware scan rank for {pkg} ({store_info.get('name') or 'unknown store'}) is {malware_rank} "
                "(not TRUSTED); verify the APK signing certificate before installing."
            )

        if meta.get("obb"):
            warnings.append(
                "Aptoide metadata indicates companion OBB expansion data; Grapk downloaded only the APK file."
            )

        download_candidates: List[str] = []
        for key in ("path", "path_alt"):
            cand = str(file_info.get(key) or "").strip()
            if cand and cand not in download_candidates:
                download_candidates.append(cand)

        if not download_candidates and app_id is not None:
            v3_apk = self._get_apk_info_v3(int(app_id))
            for key in ("path", "altpath"):
                cand = str(v3_apk.get(key) or "").strip()
                if cand and cand not in download_candidates:
                    download_candidates.append(cand)

        if not download_candidates:
            raise GrapkNotFoundError(
                f"Aptoide did not provide a downloadable APK URL for {pkg} (app_id={app_id})."
            )

        vername = str(file_info.get("vername") or "latest")
        vercode_raw = file_info.get("vercode")
        vercode = str(vercode_raw) if vercode_raw is not None else None
        expected_size = int(file_info.get("filesize") or meta.get("size") or 0)
        expected_md5 = str(file_info.get("md5sum") or "").strip().lower()

        output_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".aptoide_", suffix=".apk.tmp", dir=str(output_dir))
        os.close(fd)
        tmp_path = Path(tmp_name)

        last_exc: Optional[Exception] = None
        dl_headers: Dict[str, str] = {}
        try:
            for candidate_url in download_candidates:
                try:
                    _, dl_headers = self._web.download_file(
                        candidate_url,
                        tmp_path,
                        timeout=int(kwargs.get("timeout") or 300),
                        source_name=self.display_name,
                    )
                    last_exc = None
                    break
                except GrapkExecutionError as exc:
                    last_exc = exc
            if last_exc is not None:
                raise last_exc

            actual_size = tmp_path.stat().st_size if tmp_path.is_file() else 0
            if actual_size <= 0:
                raise GrapkIntegrityError(f"Downloaded APK for {pkg} from Aptoide is empty (0 bytes).")
            if expected_size > 0 and actual_size != expected_size:
                raise GrapkIntegrityError(
                    f"Size mismatch for {pkg}: Aptoide expected {expected_size} bytes, got {actual_size} bytes."
                )

            actual_md5 = self._compute_md5(tmp_path)
            if expected_md5 and actual_md5 != expected_md5:
                raise GrapkIntegrityError(
                    f"MD5 mismatch for {pkg}: Aptoide expected {expected_md5}, got {actual_md5}."
                )

            cd_name = _extract_content_disposition_filename(dl_headers)
            ext = Path(cd_name).suffix if cd_name and Path(cd_name).suffix else (Path(urlparse(download_candidates[0]).path).suffix or ".apk")
            ver_tag = vercode or re.sub(r"[^A-Za-z0-9._\-]+", "_", vername).strip("._-") or "latest"
            dest_path = output_dir / f"{pkg}-{ver_tag}{ext}"
            os.replace(tmp_path, dest_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

        return {
            "application_name": meta.get("name") or pkg,
            "version_name": vername,
            "version_code": vercode,
            "apk_path": str(dest_path),
            "app_id": app_id,
            "store_name": store_info.get("name"),
            "malware_rank": malware_rank,
            "expected_md5": expected_md5 or None,
            "actual_md5": actual_md5,
            "md5_verified": bool(expected_md5 and actual_md5 == expected_md5),
            "warnings": warnings,
        }


class GrapkAdapter:
    """Extensible custom multi-source engine hosting built-in & user-added store providers."""

    def __init__(
        self,
        *,
        providers: Optional[Sequence[GrapkSourceProvider]] = None,
        text_fetcher: TextFetcher = default_fetch_text,
        file_downloader: BinaryDownloader = default_download_binary,
        web_client: Optional[WebClient] = None,
    ) -> None:
        self._providers: Dict[str, GrapkSourceProvider] = {}
        self._aliases: Dict[str, str] = {}
        client = web_client or WebClient()

        initial = (
            list(providers)
            if providers is not None
            else [
                SamsungGalaxyStoreProvider(
                    text_fetcher=text_fetcher,
                    file_downloader=file_downloader,
                ),
                APKComboProvider(web_client=client),
                APKMirrorProvider(web_client=client),
                AptoideProvider(web_client=client),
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

    def is_app_url(self, url: str) -> bool:
        """Return True if a matched custom provider URL targets a specific app."""
        parsed = urlparse(url)
        for provider in self._providers.values():
            if provider.matches_url(parsed):
                return provider.is_app_url(parsed)
        return False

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
