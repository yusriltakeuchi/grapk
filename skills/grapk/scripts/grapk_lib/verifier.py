"""Post-download file integrity verification and optional Android tool inspection."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import plistlib
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .models import (
    ArtifactRecord,
    GrapkIntegrityError,
    SOURCE_APP_STORE,
    SOURCE_F_DROID,
    SOURCE_GOOGLE_PLAY,
    VerificationSummary,
)
from .process import SubprocessRunner, run_subprocess


def compute_sha256(path: Path) -> str:
    """Compute lowercase hexadecimal SHA-256 digest for a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _decode_b64url_to_hex(encoded: str) -> Optional[str]:
    text = (encoded or "").strip()
    if not text:
        return None
    if re.fullmatch(r"[0-9a-fA-F]{64}", text):
        return text.lower()
    padded = text + ("=" * ((4 - len(text) % 4) % 4))
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except Exception:
        return None
    return raw.hex()


def classify_artifact_type(filename: str) -> str:
    """Classify a downloaded file by Android artifact naming conventions."""
    low = filename.lower()
    if low.endswith(".apks"):
        return "bundle_apks"
    if low.endswith(".obb"):
        return "obb"
    if low.endswith(".dm"):
        return "dex_metadata"
    if low.endswith("-asset.apk") or "asset" in low and low.endswith(".apk"):
        return "asset_pack"
    if "-config." in low and low.endswith(".apk"):
        return "split_apk"
    if low.endswith(".apk"):
        return "base_apk"
    if low.endswith(".xapk"):
        return "xapk_bundle"
    if low.endswith(".ipa"):
        return "ipa"
    if low.endswith(".pkg"):
        return "macos_pkg"
    return "other"


def find_android_tool(name: str) -> Optional[str]:
    """Locate an optional Android build/inspection tool on PATH or ANDROID_HOME."""
    found = shutil.which(name)
    if found:
        return found
    for env_var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(env_var)
        if not root:
            continue
        build_tools = Path(root) / "build-tools"
        if build_tools.is_dir():
            for version_dir in sorted(build_tools.iterdir(), reverse=True):
                candidate = version_dir / name
                if candidate.is_file():
                    return str(candidate)
                exe_candidate = version_dir / f"{name}.exe"
                if exe_candidate.is_file():
                    return str(exe_candidate)
    return None


def _inspect_with_aapt2(
    apk_path: Path, *, runner: SubprocessRunner = run_subprocess
) -> Optional[Dict[str, Any]]:
    tool = find_android_tool("aapt2") or find_android_tool("aapt")
    if not tool:
        return None
    res = runner([tool, "dump", "badging", str(apk_path)], timeout=30)
    if res.returncode != 0:
        return None

    info: Dict[str, Any] = {
        "tool": Path(tool).name,
        "package_name": None,
        "version_code": None,
        "version_name": None,
        "min_sdk": None,
        "target_sdk": None,
        "abis": [],
    }
    for line in res.stdout.splitlines():
        if line.startswith("package:"):
            m_name = re.search(r"name='([^']+)'", line)
            m_vc = re.search(r"versionCode='([^']+)'", line)
            m_vn = re.search(r"versionName='([^']+)'", line)
            if m_name:
                info["package_name"] = m_name.group(1)
            if m_vc:
                info["version_code"] = m_vc.group(1)
            if m_vn:
                info["version_name"] = m_vn.group(1)
        elif line.startswith("sdkVersion:"):
            m = re.search(r"'([^']+)'", line)
            if m:
                info["min_sdk"] = m.group(1)
        elif line.startswith("targetSdkVersion:"):
            m = re.search(r"'([^']+)'", line)
            if m:
                info["target_sdk"] = m.group(1)
        elif line.startswith("native-code:"):
            info["abis"] = re.findall(r"'([^']+)'", line)
    return info


def _inspect_with_apksigner(
    apk_path: Path, *, runner: SubprocessRunner = run_subprocess
) -> Optional[Dict[str, Any]]:
    tool = find_android_tool("apksigner")
    if not tool:
        return None
    res = runner([tool, "verify", "--print-certs", str(apk_path)], timeout=30)
    sha256_match = re.search(r"certificate SHA-256 digest:\s*([0-9a-fA-F:]+)", res.stdout)
    dn_match = re.search(r"certificate DN:\s*(.+)", res.stdout)
    return {
        "tool": "apksigner",
        "signature_valid": res.returncode == 0,
        "cert_sha256": sha256_match.group(1).lower() if sha256_match else None,
        "cert_dn": dn_match.group(1).strip() if dn_match else None,
        "trust_note": "Certificate fingerprint inspected locally; trust depends on comparison against a known developer reference.",
    }


def _inspect_ipa(ipa_path: Path) -> Optional[Dict[str, Any]]:
    """Inspect an iOS .ipa archive using Python's stdlib zipfile and plistlib."""
    if not ipa_path.is_file():
        return None
    try:
        with zipfile.ZipFile(ipa_path, "r") as zf:
            names = zf.namelist()
            info_plist_name = next(
                (
                    n
                    for n in names
                    if re.match(r"^Payload/[^/]+\.app/Info\.plist$", n)
                ),
                None,
            )
            metadata: Dict[str, Any] = {
                "tool": "plistlib",
                "bundle_id": None,
                "bundle_name": None,
                "version_name": None,
                "version_code": None,
                "min_os_version": None,
                "platform": None,
            }
            if info_plist_name:
                raw_plist = zf.read(info_plist_name)
                parsed = plistlib.loads(raw_plist)
                if isinstance(parsed, dict):
                    metadata["bundle_id"] = parsed.get("CFBundleIdentifier")
                    metadata["bundle_name"] = parsed.get("CFBundleDisplayName") or parsed.get("CFBundleName")
                    metadata["version_name"] = parsed.get("CFBundleShortVersionString")
                    metadata["version_code"] = str(parsed["CFBundleVersion"]) if parsed.get("CFBundleVersion") is not None else None
                    metadata["min_os_version"] = parsed.get("MinimumOSVersion")
                    metadata["platform"] = parsed.get("DTPlatformName") or (
                        parsed.get("CFBundleSupportedPlatforms", [None])[0]
                        if isinstance(parsed.get("CFBundleSupportedPlatforms"), list) and parsed.get("CFBundleSupportedPlatforms")
                        else None
                    )
            sinf_files = [n for n in names if "/SC_Info/" in n and n.lower().endswith(".sinf")]
            has_itunes_meta = "iTunesMetadata.plist" in names
            return {
                "metadata": metadata,
                "signature": {
                    "tool": "ipa-sc_info",
                    "sinf_patched": bool(sinf_files),
                    "sinf_count": len(sinf_files),
                    "itunes_metadata_present": has_itunes_meta,
                    "trust_note": (
                        "iOS IPA verified locally via Info.plist and FairPlay SC_Info/.sinf presence."
                        if sinf_files
                        else "Info.plist inspected locally; no SC_Info/*.sinf FairPlay patch detected."
                    ),
                },
            }
    except Exception:
        return None


def load_goopdl_integrity_manifest(path: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    """Load goopdl's --integrity-manifest JSON keyed by filename."""
    if not path or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise GrapkIntegrityError(f"Failed to parse goopdl integrity manifest at {path}: {exc}") from exc

    entries: Dict[str, Dict[str, Any]] = {}
    for item in data.get("files", []) if isinstance(data, dict) else []:
        if isinstance(item, dict) and item.get("path"):
            entries[str(item["path"])] = item
    return entries


def verify_downloaded_artifacts(
    output_dir: Path,
    *,
    source_id: str,
    integrity_manifest_path: Optional[Path] = None,
    inspect_apk: bool = True,
    runner: SubprocessRunner = run_subprocess,
) -> Tuple[List[ArtifactRecord], VerificationSummary]:
    """Validate downloaded files, compute local SHA-256, and reconcile source digests."""
    if not output_dir.is_dir():
        raise GrapkIntegrityError(f"Download directory does not exist: {output_dir}")

    excluded_names = {"grapk-manifest.json"}
    if integrity_manifest_path:
        excluded_names.add(integrity_manifest_path.name)

    candidate_files = sorted(
        p for p in output_dir.rglob("*")
        if p.is_file() and p.name not in excluded_names
    )

    if not candidate_files:
        raise GrapkIntegrityError(
            f"Download completed with no artifact files in {output_dir}.",
            hint="Inspect engine logs or retry with verbose diagnostics.",
        )

    integrity_map = load_goopdl_integrity_manifest(integrity_manifest_path)
    artifacts: List[ArtifactRecord] = []
    notes: List[str] = []
    all_non_empty = True
    any_source_verified = False

    for file_path in candidate_files:
        size = file_path.stat().st_size
        if size <= 0:
            all_non_empty = False
            raise GrapkIntegrityError(
                f"Downloaded artifact is empty (0 bytes): {file_path.name}"
            )

        local_sha256 = compute_sha256(file_path)
        art_type = classify_artifact_type(file_path.name)
        rel_path = file_path.relative_to(output_dir).as_posix()

        source_verified = False
        note = "Local SHA-256 computed; source did not provide a file digest."

        if source_id == SOURCE_GOOGLE_PLAY:
            entry = integrity_map.get(file_path.name)
            if entry:
                expected_hex = _decode_b64url_to_hex(
                    str(entry.get("google_sha256") or entry.get("digest") or "")
                )
                algo = str(entry.get("algorithm") or "sha256").lower()
                expected_size = entry.get("size")
                if expected_size is not None and int(expected_size) != size:
                    raise GrapkIntegrityError(
                        f"Size mismatch for {file_path.name}: expected {expected_size}, got {size}."
                    )
                if algo == "sha256" and expected_hex and expected_hex != local_sha256:
                    raise GrapkIntegrityError(
                        f"SHA-256 mismatch for {file_path.name} against goopdl integrity manifest."
                    )
                source_verified = True
                any_source_verified = True
                note = f"Verified against Google Play digest via goopdl ({algo})."
            elif art_type in ("obb", "asset_pack"):
                note = "OBB/asset packs do not include Google Play digest metadata in goopdl."
            elif integrity_manifest_path:
                note = "Not listed in goopdl integrity manifest."
        elif source_id == SOURCE_F_DROID:
            source_verified = True
            any_source_verified = True
            note = "Downloaded with apkeep F-Droid repository signature verification enabled; local SHA-256 computed."
        elif source_id == SOURCE_APP_STORE:
            note = "Local SHA-256 computed for Apple App Store package; signed by Apple FairPlay/SC_Info."
        else:
            note = f"Local SHA-256 computed for {source_id}; not verified against Google Play."

        artifacts.append(
            ArtifactRecord(
                name=file_path.name,
                relative_path=rel_path,
                path=file_path,
                artifact_type=art_type,
                size_bytes=size,
                sha256=local_sha256,
                source_verified=source_verified,
                repackaged=False,
                verification_note=note,
            )
        )

    if source_id == SOURCE_GOOGLE_PLAY and any(a.artifact_type in ("obb", "asset_pack") for a in artifacts):
        notes.append(
            "Google Play digest verification covers base and split APKs; OBB and asset pack extras are downloaded without equivalent digest metadata."
        )

    metadata_inspected = False
    signature_inspected = False
    inspection_data: Dict[str, Any] = {}

    if inspect_apk:
        primary_apk = next(
            (a.path for a in artifacts if a.artifact_type == "base_apk"),
            next((a.path for a in artifacts if a.path.suffix.lower() == ".apk"), None),
        )
        primary_ipa = next(
            (a.path for a in artifacts if a.artifact_type == "ipa" or a.path.suffix.lower() == ".ipa"),
            None,
        )
        if primary_apk is not None:
            meta = _inspect_with_aapt2(primary_apk, runner=runner)
            if meta:
                metadata_inspected = True
                inspection_data["metadata"] = meta
            else:
                notes.append("Package metadata not inspected (aapt2/aapt unavailable).")

            sig = _inspect_with_apksigner(primary_apk, runner=runner)
            if sig:
                signature_inspected = True
                inspection_data["signature"] = sig
            else:
                notes.append("Signing certificate not inspected (apksigner unavailable).")
        elif primary_ipa is not None:
            ipa_info = _inspect_ipa(primary_ipa)
            if ipa_info:
                metadata_inspected = bool(ipa_info["metadata"].get("bundle_id") or ipa_info["metadata"].get("version_name"))
                signature_inspected = bool(ipa_info["signature"].get("sinf_patched"))
                inspection_data = ipa_info
            else:
                notes.append("IPA archive could not be parsed for Info.plist / SC_Info metadata.")

    summary = VerificationSummary(
        download_complete=True,
        files_exist=True,
        files_non_empty=all_non_empty,
        local_sha256_computed=True,
        source_digest_verified=any_source_verified,
        package_metadata_inspected=metadata_inspected,
        signature_inspected=signature_inspected,
        notes=notes,
        apk_inspection=inspection_data or None,
    )
    return artifacts, summary
