"""Intent and input resolver for application names, package IDs, and store URLs."""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import parse_qs, urlparse

from .engines.grapk import DEFAULT_GRAPK_ADAPTER, GrapkAdapter
from .models import (
    GrapkValidationError,
    ResolvedInput,
    SOURCE_APK_PURE,
    SOURCE_APP_STORE,
    SOURCE_F_DROID,
    SOURCE_GOOGLE_PLAY,
    SOURCE_HUAWEI,
)
from .process import (
    APPLE_APP_ID_RE,
    PACKAGE_ID_RE,
    validate_apple_app_id,
    validate_package_id,
    validate_version,
)

_UNSUPPORTED_STORE_DOMAINS = {
    "uptodown.com": "Uptodown",
    "en.uptodown.com": "Uptodown",
}

_PKG_VERSION_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)@([^\s@]+)$")


def _extract_pkg_from_segments(segments: list[str]) -> str | None:
    for segment in reversed(segments):
        if PACKAGE_ID_RE.match(segment):
            return segment
    return None


def resolve_input(
    raw_target: str,
    *,
    explicit_version: str | None = None,
    grapk_engine: Optional[GrapkAdapter] = None,
) -> ResolvedInput:
    """Resolve a URL, package ID, pkg@version spec, or search query."""
    target = (raw_target or "").strip()
    if not target:
        raise GrapkValidationError(
            "Target application name, package ID, or store URL cannot be empty."
        )

    parsed_version = validate_version(explicit_version) if explicit_version else None

    if target.startswith(("http://", "https://")):
        return _resolve_url(target, parsed_version, grapk_engine=grapk_engine)

    pkg_ver_match = _PKG_VERSION_RE.match(target)
    if pkg_ver_match:
        pkg = validate_package_id(pkg_ver_match.group(1))
        inline_ver = validate_version(pkg_ver_match.group(2))
        if parsed_version and parsed_version != inline_ver:
            raise GrapkValidationError(
                f"Conflicting versions specified: inline '@{inline_ver}' vs --version '{parsed_version}'."
            )
        return ResolvedInput(
            raw=target,
            package_id=pkg,
            query=None,
            version=parsed_version or inline_ver,
            detected_source=None,
            is_query=False,
        )

    if PACKAGE_ID_RE.match(target):
        pkg = validate_package_id(target)
        return ResolvedInput(
            raw=target,
            package_id=pkg,
            query=None,
            version=parsed_version,
            detected_source=None,
            is_query=False,
        )

    return ResolvedInput(
        raw=target,
        package_id=None,
        query=target,
        version=parsed_version,
        detected_source=None,
        is_query=True,
        app_id=validate_apple_app_id(target) if APPLE_APP_ID_RE.match(target) else None,
    )


def _resolve_url(
    url: str,
    parsed_version: str | None,
    *,
    grapk_engine: Optional[GrapkAdapter] = None,
) -> ResolvedInput:
    parsed = urlparse(url)
    host = (parsed.netloc or "").lower().split(":")[0]
    path_parts = [p for p in parsed.path.split("/") if p]
    qs = parse_qs(parsed.query)

    adapter = grapk_engine or DEFAULT_GRAPK_ADAPTER
    custom_match = adapter.match_url(url)
    if custom_match is not None:
        custom_source, custom_pkg = custom_match
        return ResolvedInput(
            raw=url,
            package_id=validate_package_id(custom_pkg) if custom_pkg else None,
            query=None,
            version=parsed_version,
            detected_source=custom_source,
            source_url=url,
            is_query=(custom_pkg is None and not adapter.is_app_url(url)),
        )

    if host in ("play.google.com", "market.android.com"):
        pkg_list = qs.get("id", [])
        pkg = validate_package_id(pkg_list[0]) if pkg_list else None
        if not pkg:
            raise GrapkValidationError(
                f"Google Play URL does not contain a valid '?id=<package>' parameter: {url}"
            )
        return ResolvedInput(
            raw=url,
            package_id=pkg,
            query=None,
            version=parsed_version,
            detected_source=SOURCE_GOOGLE_PLAY,
            source_url=url,
            is_query=False,
        )

    if host in ("apps.apple.com", "itunes.apple.com") or host.endswith(".apps.apple.com"):
        app_id: Optional[str] = None
        for seg in reversed(path_parts):
            m_id = re.match(r"^id(\d{5,20})$", seg)
            if m_id:
                app_id = validate_apple_app_id(m_id.group(1))
                break
        if not app_id and qs.get("id"):
            raw_id = qs["id"][0].strip()
            if APPLE_APP_ID_RE.match(raw_id):
                app_id = validate_apple_app_id(raw_id)
        pkg = _extract_pkg_from_segments(path_parts)
        url_country = (
            path_parts[0].upper()
            if path_parts and len(path_parts[0]) == 2 and path_parts[0].isalpha()
            else None
        )
        return ResolvedInput(
            raw=url,
            package_id=validate_package_id(pkg) if pkg else None,
            query=None,
            version=parsed_version,
            detected_source=SOURCE_APP_STORE,
            source_url=url,
            is_query=(pkg is None and app_id is None),
            app_id=app_id,
            country=url_country,
        )

    if host == "f-droid.org" or host.endswith(".f-droid.org"):
        pkg = _extract_pkg_from_segments(path_parts)
        return ResolvedInput(
            raw=url,
            package_id=validate_package_id(pkg) if pkg else None,
            query=None,
            version=parsed_version,
            detected_source=SOURCE_F_DROID,
            source_url=url,
            is_query=pkg is None,
        )

    if host == "apkpure.com" or host.endswith(".apkpure.com"):
        pkg = _extract_pkg_from_segments(path_parts)
        return ResolvedInput(
            raw=url,
            package_id=validate_package_id(pkg) if pkg else None,
            query=None,
            version=parsed_version,
            detected_source=SOURCE_APK_PURE,
            source_url=url,
            is_query=pkg is None,
        )

    if "appgallery.huawei.com" in host:
        pkg = _extract_pkg_from_segments(path_parts)
        return ResolvedInput(
            raw=url,
            package_id=validate_package_id(pkg) if pkg else None,
            query=None,
            version=parsed_version,
            detected_source=SOURCE_HUAWEI,
            source_url=url,
            is_query=pkg is None,
        )

    for domain, label in _UNSUPPORTED_STORE_DOMAINS.items():
        if host == domain or host.endswith(f".{domain}"):
            return ResolvedInput(
                raw=url,
                package_id=_extract_pkg_from_segments(path_parts),
                query=None,
                version=parsed_version,
                detected_source=None,
                unsupported_source_name=label,
                source_url=url,
                is_query=False,
            )

    return ResolvedInput(
        raw=url,
        package_id=None,
        query=None,
        version=parsed_version,
        detected_source=None,
        unsupported_source_name=host or url,
        source_url=url,
        is_query=False,
    )
