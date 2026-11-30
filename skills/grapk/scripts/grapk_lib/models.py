"""Core data models, constants, and typed exceptions for Grapk."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

SOURCE_GOOGLE_PLAY = "google-play"
SOURCE_F_DROID = "f-droid"
SOURCE_APK_PURE = "apk-pure"
SOURCE_HUAWEI = "huawei-app-gallery"
SOURCE_SAMSUNG = "samsung-galaxy-store"
SOURCE_APK_COMBO = "apk-combo"
SOURCE_APK_MIRROR = "apk-mirror"
SOURCE_APTOIDE = "aptoide"
SOURCE_APP_STORE = "app-store"

ENGINE_GOOPDL = "goopdl"
ENGINE_APKEEP = "apkeep"
ENGINE_GRAPK = "grapk"
ENGINE_IPATOOL = "ipatool"

APPLE_PLATFORMS = ("iphone", "ipad", "macos", "appletvos", "watchos", "xros")
DEFAULT_APPLE_PLATFORM = "iphone"

VALID_GOOPDL_ARCHS = ("arm64", "armv7", "x86", "x86_64", "tv")
DEFAULT_ARCH = "arm64"

APKEEP_ARCH_MAP: Dict[str, str] = {
    "arm64": "arm64-v8a",
    "armv7": "armeabi-v7a",
    "x86": "x86",
    "x86_64": "x86_64",
}

PACKAGING_MODES = ("splits", "bundle", "merge")
DEFAULT_PACKAGING_MODE = "splits"

DEFAULT_APKEEP_SOURCES = (
    SOURCE_APK_PURE,
    SOURCE_F_DROID,
    SOURCE_GOOGLE_PLAY,
    SOURCE_HUAWEI,
)

SOURCE_DISPLAY_NAMES: Dict[str, str] = {
    SOURCE_GOOGLE_PLAY: "Google Play",
    SOURCE_F_DROID: "F-Droid",
    SOURCE_APK_PURE: "APKPure",
    SOURCE_HUAWEI: "Huawei AppGallery",
    SOURCE_SAMSUNG: "Samsung Galaxy Store",
    SOURCE_APK_COMBO: "APKCombo",
    SOURCE_APK_MIRROR: "APKMirror",
    SOURCE_APTOIDE: "Aptoide",
    SOURCE_APP_STORE: "Apple App Store",
}

APKPURE_SECURITY_WARNING = (
    "APKPure is an unofficial source. EFF's apkeep documentation warns that "
    "applications distributed through APKPure have previously been modified and "
    "associated with malware. Pass --acknowledge-apkpure-risk only after "
    "explicit user confirmation."
)

MERGE_RESIGN_WARNING = (
    "Merging split APKs into a single APK requires repackaging and re-signing "
    "with a new certificate. Original Google Play signatures and SHA-256 "
    "integrity digests will no longer match the merged APK. Pass "
    "--acknowledge-merge-resign only after explicit user confirmation."
)


class GrapkError(Exception):
    """Base exception for all Grapk errors."""

    exit_code: int = 1

    def __init__(
        self,
        message: str,
        *,
        exit_code: Optional[int] = None,
        hint: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        if exit_code is not None:
            self.exit_code = exit_code
        self.hint = hint
        self.details = details or {}


class GrapkValidationError(GrapkError):
    """Invalid user input, package ID, version, architecture, or path."""

    exit_code = 2


class GrapkRoutingError(GrapkError):
    """Unsupported source or ambiguous/invalid routing configuration."""

    exit_code = 2


class GrapkSecurityError(GrapkError):
    """Blocked by a mandatory security gate (e.g. APKPure or path safety)."""

    exit_code = 2


class GrapkDependencyError(GrapkError):
    """Required native engine binary or external tool is missing."""

    exit_code = 3


class GrapkAuthError(GrapkError):
    """Authentication, token dispenser, or token pool lock failure."""

    exit_code = 3


class GrapkNotFoundError(GrapkError):
    """Application or requested version is unavailable on the selected source."""

    exit_code = 4


class GrapkRateLimitError(GrapkError):
    """Upstream rate limiting (e.g. HTTP 429)."""

    exit_code = 5


class GrapkTransientError(GrapkError):
    """Transient network or server error eligible for bounded retry."""

    exit_code = 1


class GrapkIntegrityError(GrapkError):
    """Downloaded artifact failed integrity or completeness checks."""

    exit_code = 1


class GrapkExecutionError(GrapkError):
    """General non-zero engine execution failure."""

    exit_code = 1


@dataclass(frozen=True)
class ResolvedInput:
    """Result of parsing a user target (URL, package ID, pkg@version, or query)."""

    raw: str
    package_id: Optional[str]
    query: Optional[str]
    version: Optional[str]
    detected_source: Optional[str]
    unsupported_source_name: Optional[str] = None
    source_url: Optional[str] = None
    is_query: bool = False
    app_id: Optional[str] = None
    country: Optional[str] = None


@dataclass(frozen=True)
class RoutingDecision:
    """Deterministic source and engine selection."""

    source_id: str
    source_name: str
    engine: str
    reason: str
    apkeep_source_arg: Optional[str] = None
    fallback_mode: bool = False


@dataclass
class ProcessOutput:
    """Captured result from an external subprocess execution."""

    argv: List[str]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False


@dataclass
class ArtifactRecord:
    """Metadata and verification details for a single output file."""

    name: str
    relative_path: str
    path: Path
    artifact_type: str  # base_apk, split_apk, obb, asset_pack, dex_metadata, bundle_apks, merged_apk, integrity_manifest, unknown
    size_bytes: int
    sha256: str
    source_verified: bool
    repackaged: bool = False
    verification_note: str = ""


@dataclass
class VerificationSummary:
    """Distinguished verification stages for a download."""

    download_complete: bool
    files_exist: bool
    files_non_empty: bool
    local_sha256_computed: bool
    source_digest_verified: bool
    package_metadata_inspected: bool
    signature_inspected: bool
    notes: List[str] = field(default_factory=list)
    apk_inspection: Optional[Dict[str, Any]] = None


@dataclass
class DownloadResult:
    """Consolidated result returned by DownloadManager."""

    success: bool
    application_name: str
    package_id: str
    source_id: str
    source_name: str
    engine: str
    version_name: str
    version_code: str
    architecture: str
    architecture_defaulted: bool
    packaging_mode: str
    output_dir: Path
    manifest_path: Optional[Path]
    artifacts: List[ArtifactRecord]
    verification: VerificationSummary
    install_command: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None
    error_code: Optional[int] = None
    hint: Optional[str] = None
