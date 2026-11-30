# Grapk Architecture

Grapk separates skill instructions (`skills/grapk/SKILL.md`), reference documentation (`skills/grapk/references/`), deterministic orchestration (`skills/grapk/scripts/grapk_lib/`), and mocked verification tests (`tests/`).

## Module Breakdown

- `grapk_lib/models.py` — Typed exceptions with mapped exit codes (`1`–`5`), canonical source/engine IDs, and dataclasses (`ResolvedInput`, `RoutingDecision`, `ArtifactRecord`, `VerificationSummary`, `DownloadResult`).
- `grapk_lib/process.py` — `subprocess.run(..., shell=False)` wrapper, strict regex validation for package IDs/versions/countries/proxies, path sanitization blocking writes inside the skill directory, secret scrubbing (`redact_secrets`), and optional ADB ABI inspection.
- `grapk_lib/resolver.py` — Parses marketplace URLs (`play.google.com`, `f-droid.org`, `apkpure.com`, `appgallery.huawei.com`, `galaxystore.samsung.com`, `apps.samsung.com`, `apkcombo.com`, `apkmirror.com`, `*.aptoide.com`, `apps.apple.com`, `itunes.apple.com`, plus known unsupported stores), `pkg@version` specs, raw package/bundle IDs, numeric Apple App IDs, and queries.
- `grapk_lib/router.py` — Deterministic source routing with explicit priority and a guardrail (`ensure_not_silent_google_play_apkeep`) blocking unrequested `apkeep` Google Play runs.
- `grapk_lib/engines/goopdl.py` — Native adapter for `goopdl` (`search`, `info --raw`, `latest`, `list-splits`, `inspect-delivery --json`, `download`, `fast-download`, `auth status`) and exit code mapping (`0`–`5`).
- `grapk_lib/engines/apkeep.py` — Native adapter for `apkeep` (`--help` source discovery, `-l` version listing, F-Droid JSON catalog lookup, ABI translation, APKPure risk gate, and explicit `-d <source>` enforcement).
- `grapk_lib/engines/grapk.py` — Built-in extensible Python stdlib custom multi-source engine (`GrapkAdapter`) hosting `SamsungGalaxyStoreProvider`, `APKComboProvider`, `APKMirrorProvider` (with Cloudflare block reporting), and `AptoideProvider`.
- `grapk_lib/engines/ipatool.py` — Native adapter for `ipatool` (`Kosthi/ipatool-rs 0.1.8`) handling Apple ID authentication (`auth status|login|revoke` with `password`/`password_token` scrubbing and 2FA handling), App Store search, iTunes Lookup metadata, version IDs, and SINF-patched `.ipa` downloads.
- `grapk_lib/engines/ios_device.py` — Native adapter for `pymobiledevice3` (`11.67.1`) providing `usbmux list` device discovery, Apple Lockdown pairing (`lockdown pair` / *"Trust This Computer"*), and `.ipa` installation (`apps install`).
- `grapk_lib/installer.py` & `grapk_lib/banner.py` — Cross-platform, version-locked auto-installer (`goopdl 2.0.4`, `apkeep 1.0.0`, `APKEditor 1.4.9`, `ipatool 0.1.8`, isolated `pymobiledevice3 11.67.1` venv, `pyfiglet 1.0.4`) storing tools under `~/.grapk/tools/`, plus PyFiglet welcome header rendering.
- `grapk_lib/verifier.py` — File existence/non-empty checks, local SHA-256 hashing, `goopdl` `--integrity-manifest` Base64url digest correlation, optional `aapt2`/`aapt`/`apksigner` inspection for APKs, and stdlib `zipfile`/`plistlib` `Info.plist` + `SC_Info/*.sinf` inspection for IPAs.
- `grapk_lib/packager.py` — Selectable split-APK packaging (`splits` default, `bundle` `.apks` via stdlib `zipfile`, and opt-in `merge` `.apk` via external `APKEditor`), passing `.ipa`/`.pkg` packages through unmodified.
- `grapk_lib/manifest.py` — Atomic, secret-scrubbed `grapk-manifest.json` (schema v1) writer.
- `grapk_lib/download_manager.py` — Allocates non-colliding directories under `~/Downloads/Grapk/<source>/<pkg>/<version>/`, runs bounded transient-only retries, propagates custom provider warnings, and isolates per-item errors in `bulk` queues.
- `grapk_lib/doctor.py` — Environment, binary version lock, and auth diagnostics with optional `--install` provisioning.
- `grapk_lib/cli.py` & `grapk_lib/output.py` — Unified CLI (`banner`, `doctor`, `install`, `auth`, `ios`, `search`, `info`, `latest`, `versions`, `inspect-delivery`, `download`, `bulk`) and consistent human/`--json` output.
