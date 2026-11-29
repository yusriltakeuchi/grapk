"""Standardized, secret-free grapk-manifest.json generator."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from .models import DownloadResult
from .process import redact_secrets

MANIFEST_SCHEMA_VERSION = 1
MANIFEST_FILENAME = "grapk-manifest.json"


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [_scrub_value(v) for v in value]
    if isinstance(value, dict):
        return {k: _scrub_value(v) for k, v in value.items()}
    return value


def build_manifest_dict(result: DownloadResult) -> Dict[str, Any]:
    """Build a schema-validated dictionary for grapk-manifest.json."""
    completed_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    payload: Dict[str, Any] = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "tool": "Grapk",
        "source": {
            "id": result.source_id,
            "name": result.source_name,
            "engine": result.engine,
        },
        "application": {
            "name": result.application_name or "unknown",
            "package_id": result.package_id,
            "version_name": result.version_name or "unknown",
            "version_code": result.version_code or "unknown",
        },
        "target": {
            "architecture": result.architecture,
            "architecture_defaulted": result.architecture_defaulted,
            "platform": "Android",
            "packaging_mode": result.packaging_mode,
        },
        "download": {
            "completed_at": completed_at,
            "output_directory": str(result.output_dir),
            "files": [
                {
                    "name": item.name,
                    "relative_path": item.relative_path,
                    "artifact_type": item.artifact_type,
                    "size_bytes": item.size_bytes,
                    "sha256": item.sha256,
                    "source_verified": item.source_verified,
                    "repackaged": item.repackaged,
                    "verification_note": item.verification_note,
                }
                for item in result.artifacts
            ],
        },
        "verification": {
            "download_complete": result.verification.download_complete,
            "files_exist": result.verification.files_exist,
            "files_non_empty": result.verification.files_non_empty,
            "local_sha256_computed": result.verification.local_sha256_computed,
            "source_digest_verified": result.verification.source_digest_verified,
            "package_metadata_inspected": result.verification.package_metadata_inspected,
            "signature_inspected": result.verification.signature_inspected,
            "notes": result.verification.notes,
        },
    }

    if result.verification.apk_inspection:
        payload["verification"]["apk_inspection"] = result.verification.apk_inspection
    if result.install_command:
        payload["install_command"] = result.install_command
    if result.warnings:
        payload["warnings"] = result.warnings

    return _scrub_value(payload)


def write_grapk_manifest(result: DownloadResult, *, path: Path | None = None) -> Path:
    """Serialize and atomically write grapk-manifest.json inside the download directory."""
    dest = path or (result.output_dir / MANIFEST_FILENAME)
    payload = build_manifest_dict(result)
    tmp_path = dest.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    tmp_path.replace(dest)
    return dest
