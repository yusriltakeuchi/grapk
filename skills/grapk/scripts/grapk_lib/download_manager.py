"""Unified download orchestration, directory layout, retry policy, and bulk queue."""

from __future__ import annotations

import re
import shlex
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlparse

from .engines.apkeep import ApkeepAdapter
from .engines.goopdl import GoopdlAdapter
from .engines.grapk import GrapkAdapter
from .engines.ipatool import IpatoolAdapter
from .manifest import write_grapk_manifest
from .models import (
    ArtifactRecord,
    DEFAULT_APPLE_PLATFORM,
    DEFAULT_ARCH,
    DEFAULT_PACKAGING_MODE,
    DownloadResult,
    ENGINE_APKEEP,
    ENGINE_GOOPDL,
    ENGINE_GRAPK,
    ENGINE_IPATOOL,
    GrapkError,
    GrapkSecurityError,
    GrapkTransientError,
    GrapkValidationError,
    MERGE_RESIGN_WARNING,
    SOURCE_APK_PURE,
    SOURCE_APP_STORE,
    SOURCE_GOOGLE_PLAY,
    VerificationSummary,
)
from .packager import apply_packaging_mode, validate_packaging_mode
from .process import (
    SubprocessRunner,
    detect_adb_arch,
    run_subprocess,
    safe_subdir_name,
    sanitize_output_dir,
    validate_arch,
)
from .resolver import resolve_input
from .router import route_request
from .verifier import verify_downloaded_artifacts


def build_adb_install_command(artifacts: Sequence[ArtifactRecord], output_dir: Path) -> Optional[str]:
    """Generate an `adb install-multiple` command when split APKs are present."""
    apk_paths = [
        str(item.path)
        for item in artifacts
        if item.artifact_type in ("base_apk", "split_apk", "asset_pack")
    ]
    if len(apk_paths) <= 1:
        return None
    quoted = " ".join(shlex.quote(p) for p in apk_paths)
    return f"adb install-multiple {quoted}"


def allocate_download_dir(
    root: Path,
    *,
    source_id: str,
    package_id: str,
    version_label: str,
) -> Path:
    """Create a clean, non-colliding download directory without overwriting existing files."""
    base_dir = root / safe_subdir_name(source_id) / safe_subdir_name(package_id) / safe_subdir_name(version_label)
    if not base_dir.exists() or not any(base_dir.iterdir()):
        base_dir.mkdir(parents=True, exist_ok=True)
        return base_dir

    counter = 2
    while True:
        candidate = base_dir.parent / f"{base_dir.name}_run-{counter}"
        if not candidate.exists():
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        counter += 1


class DownloadManager:
    """Coordinates resolution, routing, engine download, verification, packaging, and manifests."""

    def __init__(
        self,
        *,
        goopdl: Optional[GoopdlAdapter] = None,
        apkeep: Optional[ApkeepAdapter] = None,
        grapk_engine: Optional[GrapkAdapter] = None,
        ipatool: Optional[IpatoolAdapter] = None,
        runner: SubprocessRunner = run_subprocess,
        retry_sleep_seconds: float = 1.5,
        auto_install: bool = False,
        prefer_managed: Optional[bool] = None,
        allow_brew_fallback: bool = False,
    ) -> None:
        self.goopdl = goopdl or GoopdlAdapter(
            runner=runner,
            auto_install=auto_install,
            prefer_managed=prefer_managed,
        )
        self.apkeep = apkeep or ApkeepAdapter(
            runner=runner,
            auto_install=auto_install,
            prefer_managed=prefer_managed,
            allow_brew_fallback=allow_brew_fallback,
        )
        self.grapk = grapk_engine or GrapkAdapter()
        self.ipatool = ipatool or IpatoolAdapter(
            runner=runner,
            auto_install=auto_install,
            prefer_managed=prefer_managed,
        )
        self.runner = runner
        self.retry_sleep_seconds = retry_sleep_seconds
        self.auto_install = auto_install
        self.prefer_managed = prefer_managed

    def resolve_effective_arch(self, requested_arch: Optional[str]) -> tuple[str, bool, Optional[str]]:
        """Resolve requested architecture or default safely to arm64."""
        if requested_arch is None:
            return DEFAULT_ARCH, True, (
                "No target architecture specified; defaulted to Android 'arm64' (not host CPU)."
            )
        norm = requested_arch.strip().lower()
        if norm == "auto":
            detected, reason = detect_adb_arch(runner=self.runner)
            if detected:
                return detected, False, f"Target architecture {reason}."
            return DEFAULT_ARCH, True, (
                f"ADB auto-detection unavailable ({reason}); defaulted to Android 'arm64'."
            )
        return validate_arch(norm), False, None

    def _supported_apkeep_sources(self) -> tuple[str, ...]:
        return self.apkeep.discover_sources()

    def download_single(
        self,
        target: str,
        *,
        explicit_source: Optional[str] = None,
        version: Optional[str] = None,
        arch: Optional[str] = None,
        splits: bool = True,
        extras: bool = False,
        locale: Optional[str] = None,
        dm: bool = False,
        output_root: Optional[str] = None,
        packaging: str = DEFAULT_PACKAGING_MODE,
        acknowledge_apkpure_risk: bool = False,
        acknowledge_merge_resign: bool = False,
        apkeditor_jar: Optional[str] = None,
        fast: bool = False,
        country: Optional[str] = None,
        proxy: Optional[str] = None,
        profile: Optional[str] = None,
        allow_apkeep_google_play_fallback: bool = False,
        apkeep_ini: Optional[Path] = None,
        device_model: Optional[str] = None,
        sdk: Optional[str] = None,
        csc: Optional[str] = None,
        platform: str = DEFAULT_APPLE_PLATFORM,
        purchase: bool = True,
        keychain_passphrase: Optional[str] = None,
    ) -> DownloadResult:
        """Execute a complete single-application download workflow."""
        packaging_mode = validate_packaging_mode(packaging)
        resolved = resolve_input(
            target,
            explicit_version=version,
            grapk_engine=self.grapk,
        )
        routing = route_request(
            resolved,
            explicit_source=explicit_source,
            supported_apkeep_sources=self._supported_apkeep_sources(),
            grapk_engine=self.grapk,
            allow_apkeep_google_play_fallback=allow_apkeep_google_play_fallback,
        )

        target_ref = (
            resolved.package_id
            or (resolved.app_id if routing.engine == ENGINE_IPATOOL else None)
            or (resolved.source_url if routing.engine == ENGINE_GRAPK else None)
        )
        if not target_ref or (resolved.is_query and not (routing.engine == ENGINE_IPATOOL and resolved.app_id)):
            raise GrapkValidationError(
                f"Cannot download from query {target!r} directly without a resolved package ID.",
                hint=f"Run `grapk.py search {target!r}` first to confirm the exact package ID.",
            )

        parsed_src = urlparse(resolved.source_url or target)
        folder_pkg = resolved.package_id or (
            f"app_{resolved.app_id}"
            if routing.engine == ENGINE_IPATOOL and resolved.app_id
            else safe_subdir_name(parsed_src.path.strip("/").replace("/", "_") or parsed_src.netloc)
        )

        # Enforce mandatory security gates up front before allocating directories or hitting engines.
        if routing.source_id == SOURCE_APK_PURE and not acknowledge_apkpure_risk:
            from .models import APKPURE_SECURITY_WARNING
            raise GrapkSecurityError(
                APKPURE_SECURITY_WARNING,
                hint="Obtain explicit user confirmation and re-run with --acknowledge-apkpure-risk.",
            )
        if packaging_mode == "merge" and not acknowledge_merge_resign:
            raise GrapkSecurityError(
                MERGE_RESIGN_WARNING,
                hint="Confirm repackaging/re-signing tradeoff and re-run with --acknowledge-merge-resign, or use --packaging bundle.",
            )

        if routing.engine == ENGINE_IPATOOL:
            eff_arch, arch_defaulted, arch_note = platform, False, None
        else:
            eff_arch, arch_defaulted, arch_note = self.resolve_effective_arch(arch)
        dest_root = sanitize_output_dir(output_root)

        app_name = resolved.package_id or folder_pkg
        version_name = resolved.version or "latest"
        version_code = resolved.version if (resolved.version and resolved.version.isdigit()) else "unknown"
        warnings: List[str] = []
        if arch_note:
            warnings.append(arch_note)

        # Best-effort pre-flight metadata lookup for clean folder naming (never fatal if skipped/unavailable).
        if routing.engine == ENGINE_GOOPDL and not fast:
            try:
                info_data = self.goopdl.info(
                    resolved.package_id,
                    arch=eff_arch,
                    country=country,
                    proxy=proxy,
                    profile=profile,
                )
                app_name = info_data.get("name") or app_name
                if not resolved.version:
                    version_name = info_data.get("version_name") or version_name
                    version_code = info_data.get("version_code") or version_code
            except GrapkError:
                pass
        elif routing.engine == ENGINE_GRAPK:
            try:
                info_data = self.grapk.info(
                    target_ref,
                    source=routing.source_id,
                    arch=eff_arch,
                    country=country,
                    device_model=device_model,
                    sdk=sdk,
                    csc=csc,
                )
                app_name = info_data.get("name") or app_name
                if not resolved.version:
                    version_name = info_data.get("version_name") or version_name
                    version_code = info_data.get("version_code") or version_code
            except GrapkError:
                pass
        elif routing.engine == ENGINE_IPATOOL:
            try:
                info_data = self.ipatool.info(
                    target_ref,
                    country=country or resolved.country,
                    platform=platform,
                    keychain_passphrase=keychain_passphrase,
                )
                app_name = info_data.get("name") or app_name
                if info_data.get("package_id"):
                    folder_pkg = str(info_data["package_id"])
                if not resolved.version:
                    version_name = info_data.get("version_name") or version_name
                    version_code = info_data.get("version_code") or version_code
            except GrapkError:
                pass

        folder_label = (
            resolved.version
            or (version_code if version_code != "unknown" else None)
            or (version_name if version_name != "latest" else "latest")
        )
        download_dir = allocate_download_dir(
            dest_root,
            source_id=routing.source_id,
            package_id=folder_pkg,
            version_label=folder_label,
        )

        integrity_manifest_path: Optional[Path] = None
        engine_meta: Dict[str, Any] = {}

        if routing.engine == ENGINE_GOOPDL:
            if not fast:
                integrity_manifest_path = download_dir / "integrity.json"
            engine_meta = self._run_with_transient_retry(
                lambda: self.goopdl.download(
                    resolved.package_id,
                    output_dir=download_dir,
                    arch=eff_arch,
                    version=resolved.version,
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
            )
            if fast:
                warnings.append(
                    "goopdl fast-download mode does not write --integrity-manifest; local SHA-256 verification still ran."
                )
        elif routing.engine == ENGINE_GRAPK:
            engine_meta = self._run_with_transient_retry(
                lambda: self.grapk.download(
                    target_ref,
                    source=routing.source_id,
                    output_dir=download_dir,
                    version=resolved.version,
                    arch=eff_arch,
                    country=country,
                    device_model=device_model,
                    sdk=sdk,
                    csc=csc,
                )
            )
            app_name = engine_meta.get("application_name") or app_name
            version_name = engine_meta.get("version_name") or version_name
            version_code = engine_meta.get("version_code") or version_code
            if engine_meta.get("warnings"):
                warnings.extend(engine_meta["warnings"])
        elif routing.engine == ENGINE_IPATOOL:
            engine_meta = self._run_with_transient_retry(
                lambda: self.ipatool.download(
                    target_ref,
                    output_dir=download_dir,
                    version=resolved.version,
                    purchase=purchase,
                    platform=platform,
                    keychain_passphrase=keychain_passphrase,
                )
            )
            app_name = engine_meta.get("application_name") or app_name
            version_name = engine_meta.get("version_name") or version_name
            version_code = engine_meta.get("version_code") or version_code
        else:
            apkeep_arch = eff_arch if (arch is not None or routing.source_id != SOURCE_GOOGLE_PLAY) else None
            engine_meta = self._run_with_transient_retry(
                lambda: self.apkeep.download(
                    resolved.package_id,
                    source=routing.apkeep_source_arg or routing.source_id,
                    output_dir=download_dir,
                    version=resolved.version,
                    arch=apkeep_arch,
                    acknowledge_apkpure_risk=acknowledge_apkpure_risk,
                    allow_google_play_fallback=allow_apkeep_google_play_fallback,
                    ini_path=apkeep_ini,
                )
            )

        artifacts, verification = verify_downloaded_artifacts(
            download_dir,
            source_id=routing.source_id,
            integrity_manifest_path=integrity_manifest_path,
            inspect_apk=True,
            runner=self.runner,
        )

        # Refine version fields from optional APK inspection or goopdl filenames if still unknown.
        effective_pkg_id = resolved.package_id or folder_pkg
        if verification.apk_inspection and isinstance(
            verification.apk_inspection.get("metadata"), dict
        ):
            meta = verification.apk_inspection["metadata"]
            detected_id = meta.get("package_name") or meta.get("bundle_id")
            if not resolved.package_id and detected_id:
                effective_pkg_id = str(detected_id)
            if meta.get("bundle_name") and app_name == folder_pkg:
                app_name = str(meta["bundle_name"])
            if version_code == "unknown" and meta.get("version_code"):
                version_code = str(meta["version_code"])
            if version_name == "latest" and meta.get("version_name"):
                version_name = str(meta["version_name"])

        if version_code == "unknown":
            vc_pattern = re.compile(rf"^{re.escape(effective_pkg_id)}-(\d+)(?:-|\.)")
            for art in artifacts:
                m = vc_pattern.match(art.name)
                if m:
                    version_code = m.group(1)
                    break

        artifacts, verification, pkg_warnings = apply_packaging_mode(
            packaging_mode=packaging_mode,
            package_id=effective_pkg_id,
            version_label=folder_label,
            output_dir=download_dir,
            artifacts=artifacts,
            verification=verification,
            acknowledge_merge_resign=acknowledge_merge_resign,
            apkeditor_jar=apkeditor_jar,
            auto_install=self.auto_install,
            prefer_managed=self.prefer_managed,
            runner=self.runner,
        )
        warnings.extend(pkg_warnings)

        install_cmd = (
            None
            if routing.engine == ENGINE_IPATOOL
            else (engine_meta.get("adb_install_hint") or build_adb_install_command(artifacts, download_dir))
        )

        result = DownloadResult(
            success=True,
            application_name=app_name,
            package_id=effective_pkg_id,
            source_id=routing.source_id,
            source_name=routing.source_name,
            engine=routing.engine,
            version_name=version_name,
            version_code=version_code,
            architecture=eff_arch,
            architecture_defaulted=arch_defaulted,
            packaging_mode=packaging_mode,
            output_dir=download_dir,
            manifest_path=None,
            artifacts=artifacts,
            verification=verification,
            install_command=install_cmd,
            warnings=warnings,
        )
        result.manifest_path = write_grapk_manifest(result)
        return result

    def _run_with_transient_retry(self, fn: Any) -> Any:
        """Retry at most once on transient network failures; never retry auth/rate-limit/security."""
        try:
            return fn()
        except GrapkTransientError:
            if self.retry_sleep_seconds > 0:
                time.sleep(self.retry_sleep_seconds)
            return fn()

    def download_bulk(
        self,
        targets: Sequence[str],
        *,
        concurrency: int = 2,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Download multiple targets independently with bounded concurrency and partial-failure isolation."""
        clean_targets = [t.strip() for t in targets if t and t.strip()]
        if not clean_targets:
            raise GrapkValidationError("Bulk queue is empty; provide at least one target.")

        workers = max(1, min(int(concurrency), 3))
        results_by_index: Dict[int, Dict[str, Any]] = {}

        def _run_item(idx: int, item_target: str) -> tuple[int, Dict[str, Any]]:
            try:
                res = self.download_single(item_target, **kwargs)
                return idx, {
                    "target": item_target,
                    "status": "succeeded",
                    "result": res,
                }
            except GrapkError as exc:
                return idx, {
                    "target": item_target,
                    "status": "failed",
                    "error": str(exc),
                    "error_code": exc.exit_code,
                    "hint": exc.hint,
                }
            except Exception as exc:  # defensive isolation
                return idx, {
                    "target": item_target,
                    "status": "failed",
                    "error": str(exc),
                    "error_code": 1,
                    "hint": None,
                }

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(_run_item, i, item)
                for i, item in enumerate(clean_targets)
            ]
            for fut in as_completed(futures):
                idx, entry = fut.result()
                results_by_index[idx] = entry

        ordered = [results_by_index[i] for i in range(len(clean_targets))]
        succeeded = [entry for entry in ordered if entry["status"] == "succeeded"]
        failed = [entry for entry in ordered if entry["status"] == "failed"]

        return {
            "total": len(clean_targets),
            "succeeded_count": len(succeeded),
            "failed_count": len(failed),
            "concurrency": workers,
            "items": ordered,
        }
