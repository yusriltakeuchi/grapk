"""Deterministic source detection and engine routing for Grapk."""

from __future__ import annotations

from typing import Iterable, Optional

from .models import (
    DEFAULT_APKEEP_SOURCES,
    ENGINE_APKEEP,
    ENGINE_GOOPDL,
    GrapkRoutingError,
    GrapkSecurityError,
    ResolvedInput,
    RoutingDecision,
    SOURCE_APK_PURE,
    SOURCE_DISPLAY_NAMES,
    SOURCE_F_DROID,
    SOURCE_GOOGLE_PLAY,
    SOURCE_HUAWEI,
)

SOURCE_ALIASES = {
    "google-play": SOURCE_GOOGLE_PLAY,
    "google_play": SOURCE_GOOGLE_PLAY,
    "googleplay": SOURCE_GOOGLE_PLAY,
    "play": SOURCE_GOOGLE_PLAY,
    "play-store": SOURCE_GOOGLE_PLAY,
    "playstore": SOURCE_GOOGLE_PLAY,
    "gplay": SOURCE_GOOGLE_PLAY,
    "f-droid": SOURCE_F_DROID,
    "fdroid": SOURCE_F_DROID,
    "f_droid": SOURCE_F_DROID,
    "apk-pure": SOURCE_APK_PURE,
    "apkpure": SOURCE_APK_PURE,
    "apk_pure": SOURCE_APK_PURE,
    "huawei-app-gallery": SOURCE_HUAWEI,
    "huawei_app_gallery": SOURCE_HUAWEI,
    "huawei": SOURCE_HUAWEI,
    "appgallery": SOURCE_HUAWEI,
}


def normalize_source(raw_source: Optional[str]) -> Optional[str]:
    """Normalize human-friendly source names into canonical Grapk source IDs."""
    if raw_source is None:
        return None
    key = raw_source.strip().lower()
    if not key:
        return None
    if key in SOURCE_ALIASES:
        return SOURCE_ALIASES[key]
    raise GrapkRoutingError(
        f"Unsupported repository source: {raw_source!r}. "
        "Supported sources are: google-play, f-droid, apk-pure"
        " (and huawei-app-gallery if enabled in installed apkeep).",
        hint="Specify --source google-play, --source f-droid, or --source apk-pure.",
    )


def route_request(
    resolved: ResolvedInput,
    *,
    explicit_source: Optional[str] = None,
    configured_source: Optional[str] = None,
    supported_apkeep_sources: Iterable[str] = DEFAULT_APKEEP_SOURCES,
    allow_apkeep_google_play_fallback: bool = False,
) -> RoutingDecision:
    """Deterministically route a resolved request to goopdl or apkeep.

    Priority:
    1. Explicit source provided by the user (--source).
    2. Recognizable marketplace URL.
    3. Explicit source configuration in the current request.
    4. Default to Google Play for package ID or application name only.
    """
    apkeep_sources = set(supported_apkeep_sources)
    canonical_explicit = normalize_source(explicit_source)
    canonical_config = normalize_source(configured_source)

    if canonical_explicit:
        source_id = canonical_explicit
        reason = f"explicit --source '{canonical_explicit}'"
    elif resolved.unsupported_source_name:
        raise GrapkRoutingError(
            f"Unsupported repository: {resolved.unsupported_source_name}. "
            "Grapk only supports Google Play, F-Droid, APKPure, and verified apkeep sources.",
            hint="Use a Google Play, F-Droid, or APKPure package ID or URL.",
        )
    elif resolved.detected_source:
        source_id = resolved.detected_source
        reason = f"detected from URL ({resolved.detected_source})"
    elif canonical_config:
        source_id = canonical_config
        reason = f"explicit request configuration ({canonical_config})"
    else:
        source_id = SOURCE_GOOGLE_PLAY
        reason = "default source (Google Play)"

    if source_id == SOURCE_GOOGLE_PLAY:
        if allow_apkeep_google_play_fallback:
            if SOURCE_GOOGLE_PLAY not in apkeep_sources:
                raise GrapkRoutingError(
                    "Installed apkeep binary does not advertise 'google-play' support."
                )
            return RoutingDecision(
                source_id=SOURCE_GOOGLE_PLAY,
                source_name=SOURCE_DISPLAY_NAMES[SOURCE_GOOGLE_PLAY],
                engine=ENGINE_APKEEP,
                reason=f"{reason}; explicit apkeep Google Play fallback requested",
                apkeep_source_arg=SOURCE_GOOGLE_PLAY,
                fallback_mode=True,
            )
        return RoutingDecision(
            source_id=SOURCE_GOOGLE_PLAY,
            source_name=SOURCE_DISPLAY_NAMES[SOURCE_GOOGLE_PLAY],
            engine=ENGINE_GOOPDL,
            reason=reason,
            apkeep_source_arg=None,
            fallback_mode=False,
        )

    if source_id not in apkeep_sources:
        raise GrapkRoutingError(
            f"Source {source_id!r} is not supported by the installed apkeep binary "
            f"(available: {', '.join(sorted(apkeep_sources))}).",
            hint="Check 'grapk.py doctor' or update apkeep from https://github.com/EFForg/apkeep.",
        )

    return RoutingDecision(
        source_id=source_id,
        source_name=SOURCE_DISPLAY_NAMES.get(source_id, source_id),
        engine=ENGINE_APKEEP,
        reason=reason,
        apkeep_source_arg=source_id,
        fallback_mode=False,
    )


def ensure_not_silent_google_play_apkeep(argv: list[str], *, allow_fallback: bool) -> None:
    """Guardrail ensuring apkeep is never silently invoked against google-play."""
    if "-d" not in argv:
        raise GrapkSecurityError(
            "Internal guardrail blocked an apkeep invocation without an explicit '-d <source>' flag."
        )
    idx = argv.index("-d")
    source_val = argv[idx + 1] if idx + 1 < len(argv) else ""
    if source_val == SOURCE_GOOGLE_PLAY and not allow_fallback:
        raise GrapkSecurityError(
            "Blocked silent routing of Google Play to apkeep. Use goopdl or pass explicit fallback opt-in."
        )
