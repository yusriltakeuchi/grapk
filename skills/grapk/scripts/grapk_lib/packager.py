"""Selectable split-APK packaging handler (splits | bundle | merge)."""

from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple

from .installer import (
    LOCKED_APKEDITOR_VERSION,
    ensure_tool_installed,
    find_managed_tool,
    prefer_managed_tools,
)
from .models import (
    ArtifactRecord,
    DEFAULT_PACKAGING_MODE,
    GrapkDependencyError,
    GrapkExecutionError,
    GrapkSecurityError,
    GrapkValidationError,
    MERGE_RESIGN_WARNING,
    PACKAGING_MODES,
    VerificationSummary,
)
from .process import SubprocessRunner, redact_secrets, run_subprocess
from .verifier import compute_sha256, find_android_tool


def validate_packaging_mode(mode: Optional[str]) -> str:
    """Validate and normalize the requested split-APK packaging mode."""
    if mode is None:
        return DEFAULT_PACKAGING_MODE
    candidate = mode.strip().lower()
    if candidate not in PACKAGING_MODES:
        raise GrapkValidationError(
            f"Unsupported packaging mode: {mode!r}. Choose from: {', '.join(PACKAGING_MODES)}."
        )
    return candidate


def _require_java_binary() -> str:
    java_bin = shutil.which("java")
    if not java_bin:
        raise GrapkDependencyError(
            "Java runtime ('java') is required to run APKEditor JAR.",
            hint="Install Java (JDK/JRE 11+) and ensure 'java' is on PATH.",
        )
    return java_bin


def _find_apkeditor_command(
    explicit_jar: Optional[str] = None,
    *,
    auto_install: bool = False,
    prefer_managed: Optional[bool] = None,
    runner: SubprocessRunner = run_subprocess,
) -> List[str]:
    """Locate APKEditor executable or JAR + java runtime, auto-installing locked JAR if enabled."""
    jar_candidate = explicit_jar or os.environ.get("GRAPK_APKEDITOR_JAR")
    if jar_candidate:
        jar_path = Path(jar_candidate).expanduser()
        if not jar_path.is_file():
            raise GrapkDependencyError(
                f"Specified APKEditor JAR does not exist: {jar_path}",
                hint="Provide a valid --apkeditor-jar path or install APKEditor on PATH.",
            )
        return [_require_java_binary(), "-jar", str(jar_path)]

    managed_jar = find_managed_tool("apkeditor")
    if prefer_managed_tools(prefer_managed) and managed_jar:
        return [_require_java_binary(), "-jar", managed_jar]

    for exe_name in ("apkeditor", "APKEditor"):
        exe = shutil.which(exe_name)
        if exe:
            return [exe]

    if managed_jar:
        return [_require_java_binary(), "-jar", managed_jar]

    if auto_install:
        installed_jar = ensure_tool_installed(
            "apkeditor",
            prefer_managed=prefer_managed_tools(prefer_managed),
            runner=runner,
        )
        return [_require_java_binary(), "-jar", installed_jar]

    raise GrapkDependencyError(
        "APKEditor is not installed, so --packaging merge cannot create a single universal .apk.",
        hint=(
            f"Run `grapk.py install apkeditor` to install locked APKEditor {LOCKED_APKEDITOR_VERSION}, "
            "use '--packaging bundle' (creates a single .apks archive using Python stdlib), "
            "or pass --apkeditor-jar /path/to/APKEditor.jar (or set GRAPK_APKEDITOR_JAR)."
        ),
    )


def apply_packaging_mode(
    *,
    packaging_mode: str,
    package_id: str,
    version_label: str,
    output_dir: Path,
    artifacts: List[ArtifactRecord],
    verification: VerificationSummary,
    acknowledge_merge_resign: bool = False,
    apkeditor_jar: Optional[str] = None,
    auto_install: bool = False,
    prefer_managed: Optional[bool] = None,
    runner: SubprocessRunner = run_subprocess,
) -> Tuple[List[ArtifactRecord], VerificationSummary, List[str]]:
    """Apply the selected split-APK packaging mode without silently altering defaults."""
    mode = validate_packaging_mode(packaging_mode)
    warnings: List[str] = []

    apk_artifacts = [
        a for a in artifacts if a.artifact_type in ("base_apk", "split_apk", "asset_pack")
    ]
    split_apks = [a for a in artifacts if a.artifact_type == "split_apk"]
    if not apk_artifacts and any(a.artifact_type in ("ipa", "macos_pkg") for a in artifacts):
        return artifacts, verification, warnings

    if mode == "splits":
        return artifacts, verification, warnings

    if mode == "bundle":
        if len(apk_artifacts) <= 1 and not split_apks:
            warnings.append(
                "Single-APK download detected; created .apks bundle anyway as requested."
            )
        bundle_name = f"{package_id}-{version_label}.apks"
        bundle_path = output_dir / bundle_name
        bundle_inputs = [
            a for a in artifacts if a.artifact_type in ("base_apk", "split_apk", "asset_pack", "dex_metadata")
        ]
        if not bundle_inputs:
            raise GrapkExecutionError("No APK artifacts available to bundle into .apks.")

        with zipfile.ZipFile(bundle_path, mode="w", compression=zipfile.ZIP_STORED) as zf:
            for item in bundle_inputs:
                zf.write(item.path, arcname=item.name)

        bundle_sha = compute_sha256(bundle_path)
        all_inputs_verified = all(
            item.source_verified for item in bundle_inputs if item.artifact_type in ("base_apk", "split_apk")
        )
        bundle_record = ArtifactRecord(
            name=bundle_name,
            relative_path=bundle_path.relative_to(output_dir).as_posix(),
            path=bundle_path,
            artifact_type="bundle_apks",
            size_bytes=bundle_path.stat().st_size,
            sha256=bundle_sha,
            source_verified=all_inputs_verified,
            repackaged=False,
            verification_note=(
                "Unmodified original APK splits bundled into a single .apks ZIP container."
            ),
        )
        updated = list(artifacts) + [bundle_record]
        verification.notes.append(
            f"Created unmodified .apks bundle '{bundle_name}' containing {len(bundle_inputs)} original files."
        )
        return updated, verification, warnings

    # mode == "merge" (opt-in only)
    if not acknowledge_merge_resign:
        raise GrapkSecurityError(
            MERGE_RESIGN_WARNING,
            hint="Confirm with the user and pass --acknowledge-merge-resign, or use --packaging bundle for an unmodified .apks archive.",
        )

    if len(apk_artifacts) <= 1 and not split_apks:
        warnings.append(
            "Only one APK was downloaded; no split merging was necessary."
        )
        return artifacts, verification, warnings

    cmd_prefix = _find_apkeditor_command(
        apkeditor_jar,
        auto_install=auto_install,
        prefer_managed=prefer_managed,
        runner=runner,
    )
    merged_name = f"{package_id}-{version_label}-merged.apk"
    merged_path = output_dir / merged_name

    # Stage only the APK files into an isolated temporary folder so APKEditor does not touch OBB/manifests.
    with tempfile.TemporaryDirectory(prefix="grapk_merge_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        for item in apk_artifacts:
            shutil.copy2(item.path, tmp_path / item.name)

        merge_argv = [*cmd_prefix, "m", "-i", str(tmp_path), "-o", str(merged_path)]
        res = runner(merge_argv, timeout=300)
        if res.returncode != 0 or not merged_path.is_file():
            err_detail = redact_secrets((res.stderr or res.stdout).strip())
            raise GrapkExecutionError(
                f"APKEditor failed to merge split APKs into {merged_name}: {err_detail or 'unknown error'}"
            )

    signed_note = "Merged APK has not been signed yet; sign with apksigner before installing."
    apksigner_bin = find_android_tool("apksigner")
    if apksigner_bin:
        verify_res = runner([apksigner_bin, "verify", str(merged_path)], timeout=30)
        if verify_res.returncode == 0:
            signed_note = "Merged APK carries a valid local signature (re-signed; not original publisher signature)."
        else:
            warnings.append(
                f"Merged APK '{merged_name}' is unsigned; Android requires signing before installation (e.g. via apksigner)."
            )
    else:
        warnings.append(
            f"Merged APK '{merged_name}' was created by APKEditor; verify/sign with apksigner before installing."
        )

    merged_sha = compute_sha256(merged_path)
    merged_record = ArtifactRecord(
        name=merged_name,
        relative_path=merged_path.relative_to(output_dir).as_posix(),
        path=merged_path,
        artifact_type="merged_apk",
        size_bytes=merged_path.stat().st_size,
        sha256=merged_sha,
        source_verified=False,
        repackaged=True,
        verification_note=(
            f"Repackaged single APK merged from {len(apk_artifacts)} splits. "
            f"Original source signature/digests do NOT apply. {signed_note}"
        ),
    )
    updated = list(artifacts) + [merged_record]
    verification.notes.append(
        f"Created opt-in merged APK '{merged_name}' (repackaged=true, source_verified=false); original splits preserved."
    )
    warnings.append(
        "Merged APK is repackaged and no longer matches original Google Play digests or publisher signatures."
    )
    return updated, verification, warnings
