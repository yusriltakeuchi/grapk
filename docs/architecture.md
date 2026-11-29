# Grapk Architecture

Grapk separates skill instructions (`skills/grapk/SKILL.md`), reference documentation (`skills/grapk/references/`), deterministic orchestration (`skills/grapk/scripts/grapk_lib/`), and mocked verification tests (`tests/`).

## Module Breakdown

- `grapk_lib/models.py` — Typed exceptions with mapped exit codes (`1`–`5`), canonical source/engine IDs, and dataclasses (`ResolvedInput`, `RoutingDecision`, `ArtifactRecord`, `VerificationSummary`, `DownloadResult`).
- `grapk_lib/process.py` — `subprocess.run(..., shell=False)` wrapper, strict regex validation for package IDs/versions/countries/proxies, path sanitization blocking writes inside the skill directory, secret scrubbing (`redact_secrets`), and optional ADB ABI inspection.
- `grapk_lib/resolver.py` — Parses marketplace URLs (`play.google.com`, `f-droid.org`, `apkpure.com`, `appgallery.huawei.com`, plus known unsupported stores), `pkg@version` specs, raw package IDs, and queries.
- `grapk_lib/router.py` — Deterministic source routing with explicit priority and a guardrail (`ensure_not_silent_google_play_apkeep`) blocking unrequested `apkeep` Google Play runs.
- `grapk_lib/engines/goopdl.py` — Native adapter for `goopdl` (`search`, `info --raw`, `latest`, `list-splits`, `inspect-delivery --json`, `download`, `fast-download`, `auth status`) and exit code mapping (`0`–`5`).
- `grapk_lib/engines/apkeep.py` — Native adapter for `apkeep` (`--help` source discovery, `-l` version listing, F-Droid JSON catalog lookup, ABI translation, APKPure risk gate, and explicit `-d <source>` enforcement).
- `grapk_lib/verifier.py` — File existence/non-empty checks, local SHA-256 hashing, `goopdl` `--integrity-manifest` Base64url digest correlation, and optional `aapt2`/`aapt`/`apksigner` inspection.
- `grapk_lib/packager.py` — Selectable split-APK packaging (`splits` default, `bundle` `.apks` via stdlib `zipfile`, and opt-in `merge` `.apk` via external `APKEditor`).
- `grapk_lib/manifest.py` — Atomic, secret-scrubbed `grapk-manifest.json` (schema v1) writer.
- `grapk_lib/download_manager.py` — Allocates non-colliding directories under `~/Downloads/Grapk/<source>/<pkg>/<version>/`, runs bounded transient-only retries, and isolates per-item errors in `bulk` queues.
- `grapk_lib/doctor.py` — Environment and binary diagnostics without side effects or auto-installs.
- `grapk_lib/cli.py` & `grapk_lib/output.py` — Unified CLI and consistent human/`--json` output.
