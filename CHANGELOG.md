# Changelog

All notable changes to **Grapk** will be documented in this file.

## [0.5.0] - 2026-11-30

### Added
- **Apple App Store (`.ipa`) support via `IpatoolAdapter`** (`engines/ipatool.py`, `Kosthi/ipatool-rs 0.1.8`): supports `app-store` source routing (`--source app-store`, `apps.apple.com`, `itunes.apple.com`, numeric Apple App IDs), Apple ID authentication (`grapk.py auth status|login|logout` with OS Keychain reuse, interactive/stdin password handling, and Apple 2FA `--auth-code` / `requires_2fa` reporting), App Store search, public iTunes Lookup metadata, version ID listing (`version list` newest-first + `coleleavitt/ipatool-rs` `list-versions` fallback), and `.ipa` downloads with default free-license `--purchase` (`--no-purchase` opt-out) and explicit `.ipa` `-o` file path handling.
- **iOS Device Pairing & `.ipa` Installation via `IosDeviceAdapter`** (`engines/ios_device.py`, `pymobiledevice3 11.67.1`): adds `grapk.py ios devices`, `grapk.py ios pair` (*"Trust This Computer"* lockdown pairing), and `grapk.py ios install`, plus post-download `[y/N]` interactive install prompts (and `--install-device` / `--udid` flags) alongside guided `SKILL.md` prompts.
- **Isolated `pymobiledevice3` & Prebuilt `ipatool` Auto-Installer** (`installer.py`, `doctor.py`): pins `ipatool 0.1.8` (`.tar.xz`/`.zip` with SHA-256 verification) and `pymobiledevice3 11.67.1` in an isolated `~/.grapk/tools/pymobiledevice3/11.67.1/venv/` virtualenv (`uv` or stdlib `venv` + `pip`), wired into `grapk.py install` and `grapk.py doctor`.
- **Stdlib `.ipa` Verification & Packaging Bypass** (`verifier.py`, `packager.py`): inspects `Payload/*.app/Info.plist`, FairPlay `SC_Info/*.sinf`, and `iTunesMetadata.plist` using `zipfile` + `plistlib`, and passes `.ipa`/`.pkg` packages through Android split-APK packager modes unmodified.
- **Credential Scrubbing Guards** (`process.py`, `engines/ipatool.py`): immediately strips `password` and `password_token` from `ipatool auth info --format json` output and extends `redact_secrets()` for Apple credentials/passphrases.
- Unit tests in `tests/test_ipatool_adapter.py`, `tests/test_ios_device.py`, `tests/test_installer.py`, `tests/test_resolver.py`, and `tests/test_router.py` (121 total passing tests).

### Changed
- Updated `SKILL.md` with mandatory App Store auth method onboarding prompts (Keychain reuse vs email/password + 2FA) and post-download iOS device install confirmation prompts.
- Updated `README.md`, `docs/architecture.md`, `docs/examples.md`, `supported-sources.md`, `source-routing.md`, and `engine-reference.md` for Apple App Store and `pymobiledevice3`.

## [0.4.0] - 2026-11-30

### Added
- **`AptoideProvider` (`aptoide`)** inside `GrapkAdapter` (`engines/grapk.py`): supports keyword search (`ws75.aptoide.com/api/7/apps/search` with `web-api-cache.aptoide.com` fallback), app metadata & historical version lookup (`app/getMeta`, `app/getVersions`, plus `webservices/3/getApkInfo/id:<id>/json` fallback), and direct `.apk` downloads from `pool.apk.aptoide.com`.
- **Aptoide URL & Subdomain Resolution** (`resolver.py`, `engines/grapk.py`): supports `aptoide.com` and `<uname>.en.aptoide.com` URLs (including `?app_id=` query links and subdomain-only `/app` pages) via `GrapkAdapter.is_app_url()`.
- **MD5 + Size Verification & Malware Scan Warnings**: enforces strict byte-length (`filesize`) and MD5 (`md5sum`) verification on Aptoide downloads and surfaces non-blocking warnings via `download_manager.py` when `file.malware.rank` is not `TRUSTED` (`UNKNOWN`, `WARNING`, `CRITICAL`) or when companion OBB metadata is present.
- Unit tests in `tests/test_grapk_adapter.py`, `tests/test_resolver.py`, and `tests/test_router.py` covering Aptoide search, info/version resolution, MD5 mismatch errors, malware rank warnings, and URL routing.

### Changed
- Removed `aptoide.com` and `en.aptoide.com` from `_UNSUPPORTED_STORE_DOMAINS` in `resolver.py` and added `aptoide` source aliases in `router.py`.
- Updated `download_manager.py` to propagate `GrapkAdapter` warnings into `DownloadResult` / `grapk-manifest.json` and safely derive download subfolder names for query-only Aptoide URLs.
- Updated `README.md`, `SKILL.md`, `source-routing.md`, `supported-sources.md`, and `engine-reference.md` with Aptoide capability and routing documentation.

## [0.3.0] - 2026-11-30

### Added
- **`APKComboProvider` (`apk-combo`)** inside `GrapkAdapter` (`engines/grapk.py`): supports live keyword search (`apkcombo.com/search`), `/app/<pkg>/` package resolution, `/download/apk` form POST (`soqplay_download_file`) → `303` redirect to `dl.dlapk.net`, and `Content-Length` + local SHA-256 verification for `.apk` / `.xapk` downloads.
- **`APKMirrorProvider` (`apk-mirror`)** inside `GrapkAdapter` (`engines/grapk.py`): clean-room HTML scraper for `apkmirror.com` (`?post_type=app_release&searchtype=app&s=`, `all_versions`, `.variants-table`, `downloadButton`, `.card-with-tabs`) with explicit Cloudflare anti-bot challenge detection (`HTTP 403` / `Cf-Mitigated: challenge`) and no bypass.
- Shared cookie-aware `WebClient` in `engines/grapk.py` for custom web-based store providers.
- Unit tests in `tests/test_grapk_adapter.py`, `tests/test_resolver.py`, and `tests/test_router.py` covering APKCombo, APKMirror, URL routing, and Cloudflare challenge reporting.

### Changed
- Updated `resolver.py`, `router.py`, `download_manager.py`, and `cli.py` so `GrapkAdapter` sources work cleanly with both reverse-domain package IDs and slug-based store URLs (`apkmirror.com/apk/<org>/<repo>/`).
- Updated `README.md`, `SKILL.md`, `source-routing.md`, `supported-sources.md`, and `engine-reference.md` with APKCombo and APKMirror routing and capability matrices.

## [0.2.0] - 2026-11-30

### Added
- **Version-locked cross-platform auto-installer** (`installer.py`, `grapk.py install`, `grapk.py doctor --install`): detects host OS and CPU architecture and installs SHA-256-verified locked versions of `goopdl` (`2.0.4`), `apkeep` (`1.0.0`), `APKEditor` (`1.4.9`), and `pyfiglet` (`1.0.4`) into `~/.grapk/tools/` outside the skill directory.
- **PyFiglet welcome banner** (`banner.py`, `grapk.py banner`, `SKILL.md` Step 0): renders the `Grapk` ASCII header along with version, author (`@yusriltakeuchi`), and repository URL (`https://github.com/yusriltakeuchi/grapk`) on agent invocations and human-readable CLI output (`--no-banner` to suppress).
- **Extensible custom `GrapkAdapter` engine** (`engines/grapk.py`) with pluggable `GrapkSourceProvider` registration (`register_provider()`), URL matching, and alias routing.
- **Samsung Galaxy Store provider** (`samsung-galaxy-store`) inside `GrapkAdapter`: supports `galaxystore.samsung.com` and `apps.samsung.com` URLs, `--device-model` / `--sdk` / `--csc` / `--country` overrides, and `contentSize` verification; documented in [docs/samsung-galaxy-store.md](docs/samsung-galaxy-store.md) with 38 live-verified Samsung packages.

### Changed
- Updated `README.md` with the unified Supported Store Sources table and Samsung Galaxy Store documentation link.
- Updated `SKILL.md`, `source-routing.md`, `supported-sources.md`, and `engine-reference.md` for `GrapkAdapter`, `samsung-galaxy-store`, locked tool versions, and the mandatory PyFiglet welcome header.

## [0.1.0] - 2026-11-29

### Added
- Initial release of the **Grapk** Agent Skill (`skills/grapk/`) and Python 3.9+ standard-library CLI (`skills/grapk/scripts/grapk.py`).
- Deterministic source router (`google-play` -> `goopdl`; `f-droid`, `apk-pure`, and verified `apkeep` sources -> `apkeep`; explicit rejection for unsupported sources).
- Native `goopdl` adapter supporting `search`, `info --raw`, `latest`, `list-splits`, `inspect-delivery --json`, `download`, `fast-download`, and read-only `auth status`.
- Native `apkeep` adapter with explicit `-d <source>` enforcement, dynamic source discovery, F-Droid search/version metadata, ABI translation, and mandatory APKPure risk acknowledgment gating.
- Selectable split-APK packaging modes: `splits` (unmodified default), `bundle` (`.apks` ZIP container via stdlib `zipfile`), and opt-in `merge` (single `.apk` via external `APKEditor` with explicit `--acknowledge-merge-resign`).
- Integrity verification (`sha256`, `goopdl` `--integrity-manifest` reconciliation, optional `aapt2`/`aapt`/`apksigner`/`apkanalyzer` inspection) and secret-free `grapk-manifest.json` generation.
- `doctor` environment diagnostic command and deterministic `unittest` suite with mocked subprocesses and HTTP fixtures.
