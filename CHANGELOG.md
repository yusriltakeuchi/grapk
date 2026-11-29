# Changelog

All notable changes to **Grapk** will be documented in this file.

## [0.1.0] - 2026-11-29

### Added
- Initial release of the **Grapk** Agent Skill (`skills/grapk/`) and Python 3.9+ standard-library CLI (`skills/grapk/scripts/grapk.py`).
- Deterministic source router (`google-play` -> `goopdl`; `f-droid`, `apk-pure`, and verified `apkeep` sources -> `apkeep`; explicit rejection for unsupported sources).
- Native `goopdl` adapter supporting `search`, `info --raw`, `latest`, `list-splits`, `inspect-delivery --json`, `download`, `fast-download`, and read-only `auth status`.
- Native `apkeep` adapter with explicit `-d <source>` enforcement, dynamic source discovery, F-Droid search/version metadata, ABI translation, and mandatory APKPure risk acknowledgment gating.
- Selectable split-APK packaging modes: `splits` (unmodified default), `bundle` (`.apks` ZIP container via stdlib `zipfile`), and opt-in `merge` (single `.apk` via external `APKEditor` with explicit `--acknowledge-merge-resign`).
- Integrity verification (`sha256`, `goopdl` `--integrity-manifest` reconciliation, optional `aapt2`/`aapt`/`apksigner`/`apkanalyzer` inspection) and secret-free `grapk-manifest.json` generation.
- `doctor` environment diagnostic command and deterministic `unittest` suite with mocked subprocesses and HTTP fixtures.
