"""Deterministic source detection and engine routing for Grapk."""

from __future__ import annotations

from typing import Dict, Iterable, Optional

from .engines.grapk import DEFAULT_GRAPK_ADAPTER, GrapkAdapter
from .models import (
    DEFAULT_APKEEP_SOURCES,
    ENGINE_APKEEP,
    ENGINE_GOOPDL,
    ENGINE_GRAPK,
    ENGINE_IPATOOL,
    GrapkRoutingError,
    GrapkSecurityError,
    ResolvedInput,
    RoutingDecision,
    SOURCE_APK_COMBO,
    SOURCE_APK_MIRROR,
    SOURCE_APK_PURE,
    SOURCE_APP_STORE,
    SOURCE_APTOIDE,
    SOURCE_DISPLAY_NAMES,
    SOURCE_F_DROID,
    SOURCE_GOOGLE_PLAY,
    SOURCE_HUAWEI,
    SOURCE_SAMSUNG,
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
    "samsung-galaxy-store": SOURCE_SAMSUNG,
    "samsung_galaxy_store": SOURCE_SAMSUNG,
    "samsung galaxy store": SOURCE_SAMSUNG,
    "galaxy-store": SOURCE_SAMSUNG,
    "galaxy_store": SOURCE_SAMSUNG,
    "galaxystore": SOURCE_SAMSUNG,
    "samsung-store": SOURCE_SAMSUNG,
    "samsung_store": SOURCE_SAMSUNG,
    "samsung": SOURCE_SAMSUNG,
    "apk-combo": SOURCE_APK_COMBO,
    "apkcombo": SOURCE_APK_COMBO,
    "apk_combo": SOURCE_APK_COMBO,
    "apk-mirror": SOURCE_APK_MIRROR,
    "apkmirror": SOURCE_APK_MIRROR,
    "apk_mirror": SOURCE_APK_MIRROR,
    "aptoide": SOURCE_APTOIDE,
    "aptoide-store": SOURCE_APTOIDE,
    "aptoide_store": SOURCE_APTOIDE,
    "app-store": SOURCE_APP_STORE,
    "appstore": SOURCE_APP_STORE,
    "app_store": SOURCE_APP_STORE,
    "apple-app-store": SOURCE_APP_STORE,
    "apple": SOURCE_APP_STORE,
    "ios": SOURCE_APP_STORE,
    "ipa": SOURCE_APP_STORE,
}


def normalize_source(
    raw_source: Optional[str],
    *,
    extra_aliases: Optional[Dict[str, str]] = None,
) -> Optional[str]:
    """Normalize human-friendly source names into canonical Grapk source IDs."""
    if raw_source is None:
        return None
    key = raw_source.strip().lower()
    if not key:
        return None
    merged_aliases = dict(SOURCE_ALIASES)
    merged_aliases.update(DEFAULT_GRAPK_ADAPTER.source_aliases())
    if extra_aliases:
        merged_aliases.update(extra_aliases)
    if key in merged_aliases:
        return merged_aliases[key]
    raise GrapkRoutingError(
        f"Unsupported repository source: {raw_source!r}. "
        "Supported sources are: google-play, f-droid, apk-pure, samsung-galaxy-store, apk-combo, apk-mirror, aptoide, app-store"
        " (and huawei-app-gallery if enabled in installed apkeep, or registered GrapkAdapter sources).",
        hint="Specify --source google-play, --source f-droid, --source apk-pure, --source samsung-galaxy-store, --source apk-combo, --source apk-mirror, --source aptoide, or --source app-store.",
    )


def route_request(
    resolved: ResolvedInput,
    *,
    explicit_source: Optional[str] = None,
    configured_source: Optional[str] = None,
    supported_apkeep_sources: Iterable[str] = DEFAULT_APKEEP_SOURCES,
    supported_grapk_sources: Optional[Iterable[str]] = None,
    grapk_engine: Optional[GrapkAdapter] = None,
    allow_apkeep_google_play_fallback: bool = False,
) -> RoutingDecision:
    """Deterministically route a resolved request to goopdl, apkeep, or custom GrapkAdapter.

    Priority:
    1. Explicit source provided by the user (--source).
    2. Recognizable marketplace URL.
    3. Explicit source configuration in the current request.
    4. Default to Google Play for package ID or application name only.
    """
    custom_adapter = grapk_engine or DEFAULT_GRAPK_ADAPTER
    grapk_sources = set(
        supported_grapk_sources
        if supported_grapk_sources is not None
        else custom_adapter.supported_sources()
    )
    extra_aliases = custom_adapter.source_aliases()
    custom_display_names = custom_adapter.display_names()

    apkeep_sources = set(supported_apkeep_sources)
    canonical_explicit = normalize_source(explicit_source, extra_aliases=extra_aliases)
    canonical_config = normalize_source(configured_source, extra_aliases=extra_aliases)

    if canonical_explicit:
        source_id = canonical_explicit
        reason = f"explicit --source '{canonical_explicit}'"
    elif resolved.unsupported_source_name:
        raise GrapkRoutingError(
            f"Unsupported repository: {resolved.unsupported_source_name}. "
            "Grapk supports Google Play, F-Droid, APKPure, Samsung Galaxy Store, APKCombo, APKMirror, and verified apkeep/custom sources.",
            hint="Use a supported package ID or marketplace URL.",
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

    if source_id == SOURCE_APP_STORE:
        return RoutingDecision(
            source_id=SOURCE_APP_STORE,
            source_name=SOURCE_DISPLAY_NAMES[SOURCE_APP_STORE],
            engine=ENGINE_IPATOOL,
            reason=reason,
            apkeep_source_arg=None,
            fallback_mode=False,
        )

    if source_id in grapk_sources:
        return RoutingDecision(
            source_id=source_id,
            source_name=custom_display_names.get(
                source_id, SOURCE_DISPLAY_NAMES.get(source_id, source_id)
            ),
            engine=ENGINE_GRAPK,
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
