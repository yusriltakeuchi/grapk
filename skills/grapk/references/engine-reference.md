# Engine Reference

Grapk wraps two native CLI engines via `subprocess.run(..., shell=False)` without reimplementing store protocols, and pins tested dependency versions in `scripts/grapk_lib/installer.py`:

| Tool | Locked Version | Install Channel & Integrity |
|---|---|---|
| `goopdl` | `2.0.4` | GitHub Release `v2.0.4` standalone binaries (`macos`/`linux`/`windows` × `arm64`/`x86_64`) + SHA-256 verification |
| `apkeep` | `1.0.0` | GitHub Release `1.0.0` binaries (Linux/Windows) + SHA-256 verification; macOS via `cargo install apkeep --version 1.0.0 --locked` (or opt-in `--allow-brew-fallback` -> Homebrew `1.1.0`, which drops `huawei-app-gallery`) |
| `APKEditor` | `1.4.9` | GitHub Release `V1.4.9` (`APKEditor-1.4.9.jar`) + SHA-256 verification (requires `java` 11+ on `PATH`) |
| `pyfiglet` | `1.0.4` | PyPI pure-Python wheel (`py3-none-any.whl`) + SHA-256 verification (auto-cached when absent from Python env) |

Auto-installed tools are stored in `~/.grapk/tools/<tool>/<version>/` (override via `GRAPK_TOOLS_DIR`), never inside the skill directory. Use `grapk.py install` to pre-install all locked tools, or `--no-auto-install` / `GRAPK_AUTO_INSTALL=0` to disable automatic installation.

## 1. Primary Engine: `goopdl` (Google Play)

Verified against `goopdl 2.0.4` ([official docs](https://villoh.github.io/goopdl/docs/commands/)).

### Commands used by Grapk

| Grapk operation | `goopdl` command | Key flags |
|---|---|---|
| Search | `goopdl search <query>` | `--limit`, `--arch`, `--country`, `--proxy`, `--profile` |
| App info | `goopdl info <pkg> --raw` | `--arch`, `--country`, `--proxy`, `--profile` |
| Rollout latest | `goopdl latest <pkg>` | `--arch`, `--stable`, `--country`, `--proxy`, `--profile` |
| List splits | `goopdl list-splits <pkg>` | `--arch` |
| Inspect delivery | `goopdl inspect-delivery <pkg> --version <vc> --json` | `--arch`, `--country`, `--proxy`, `--profile` |
| Download (default) | `goopdl download <pkg>` | `-o`, `-a`, `--splits`/`--no-splits`, `--extras`/`--no-extras`, `-v`, `-l`, `--dm`, `-c`, `-p`, `--profile`, `--integrity-manifest` |
| Fast download (`--fast`) | `goopdl fast-download <pkg>` | `-o`, `-a`, `--splits`/`--no-splits`, `--extras`/`--no-extras`, `-c`, `-p`, `--profile` |
| Auth status | `goopdl auth status` | Read-only; never prints token values |

> **Important difference:** `goopdl download` defaults to `--no-splits`, whereas Grapk passes `--splits` by default so complete installable app bundles are retrieved unless `--no-splits` / `--base-only` is requested.

### `goopdl` Exit Codes

| Exit Code | Meaning | Grapk Handling |
|---|---|---|
| `0` | Success | Proceed to verification & manifest |
| `1` | General or integrity error | Surface error; mark integrity failure if digest mismatch |
| `2` | Invalid input or credential configuration | `GrapkValidationError` (no retry) |
| `3` | Authentication failed or token pool busy | `GrapkAuthError` (advise waiting if pool busy; never spam dispenser) |
| `4` | Version or package unavailable (404) | `GrapkNotFoundError` (no retry) |
| `5` | Rate limited (HTTP 429) | `GrapkRateLimitError` (respect engine backoff; no retry storm) |

---

## 2. Secondary Engine: `apkeep` (Alternative Repositories)

Verified against `apkeep 1.0.0` ([EFForg/apkeep](https://github.com/EFForg/apkeep)).

### Verified Source Identifiers (`-d / --download-source`)
`apkeep 1.0.0 --help` advertises:
- `apk-pure` (APKPure)
- `f-droid` (F-Droid)
- `google-play` (Disabled by default in Grapk; requires explicit fallback opt-in + user credentials)
- `huawei-app-gallery` (Recognized dynamically when present in local `apkeep --help`)

> **Critical guardrail:** `apkeep 1.0.0` defaults `-d` to `apk-pure` (older versions defaulted to `google-play`). Grapk **always** passes `-d <source>` explicitly.

### Commands used by Grapk

| Operation | Invocation | Notes |
|---|---|---|
| Version list (F-Droid) | `apkeep -l -a <pkg> -d f-droid -o output_format=json` | JSON output supported natively |
| Version list (APKPure) | `apkeep -l -a <pkg> -d apk-pure` | Does not require `acknowledge_dangers=true` |
| Download (F-Droid) | `apkeep -a <pkg>[@<ver>] -d f-droid [-o arch=<abi>] <out>` | Preserves F-Droid index signature verification |
| Download (APKPure) | `apkeep -a <pkg>[@<ver>] -d apk-pure -o acknowledge_dangers=true[,arch=<abi>] <out>` | Blocked unless `--acknowledge-apkpure-risk` is passed |

### Architecture Translation

| Grapk / `goopdl` arch | `apkeep` `-o arch=...` |
|---|---|
| `arm64` | `arm64-v8a` |
| `armv7` | `armeabi-v7a` |
| `x86` | `x86` |
| `x86_64` | `x86_64` |
| `tv` | Not supported by `apkeep` (rejected cleanly) |

---

## 3. Custom Extensible Engine: `GrapkAdapter` (`engines/grapk.py`)

`GrapkAdapter` hosts built-in Python stdlib store providers and allows adding new custom repositories by implementing `GrapkSourceProvider` and calling `register_provider()`.

### Built-in Provider: `SamsungGalaxyStoreProvider` (`samsung-galaxy-store`)
- Queries Samsung's official `https://vas.samsungapps.com/stub/stubDownload.as` XML stub endpoint (pure Python `urllib.request` + `xml.etree.ElementTree`, zero external binaries).
- **Defaults & Overrides**: `model=SM-S928B` (`--device-model` / `GRAPK_SAMSUNG_MODEL`), `sdk=34` (`--sdk` / `GRAPK_SAMSUNG_SDK`), `csc=DBT` (`--csc` / `GRAPK_SAMSUNG_CSC` or mapped from `--country`).
- **ABI Mapping**: `arm64`/`x86_64` -> `abiType=64`, `armv7`/`x86` -> `abiType=32` (`tv` rejected cleanly).
- **Verification**: Enforces exact byte-length match against Samsung's `<contentSize>`, computes local SHA-256, and runs optional `aapt2`/`apksigner` inspection.

### Built-in Provider: `APKComboProvider` (`apk-combo`)
- Uses `https://apkcombo.com` (`/search/<q>`, `/app/<pkg>/` -> `/download/apk` form POST `soqplay_download_file` -> `303` redirect to `dl.dlapk.net`).
- Supports search, metadata/current version inspection, and direct `.apk` / `.xapk` downloads with `Content-Length` verification.

### Built-in Provider: `APKMirrorProvider` (`apk-mirror`)
- Clean-room HTML parser for `https://www.apkmirror.com` (`?post_type=app_release&searchtype=app&s=`, `.variants-table`, `a.downloadButton`, `.card-with-tabs` final download link).
- Detects Cloudflare anti-bot challenges (`HTTP 403` / `Cf-Mitigated: challenge`) and fails honestly with `GrapkExecutionError` without bypassing.

### Built-in Provider: `AptoideProvider` (`aptoide`)
- Uses Aptoide JSON APIs (`https://ws75.aptoide.com/api/7/apps/search`, `app/getMeta`, `app/getVersions`) with fallbacks to `https://web-api-cache.aptoide.com/search` and `https://webservices.aptoide.com/webservices/3/getApkInfo/id:<id>/json`.
- Supports keyword search, package ID and `*.aptoide.com` URL resolution (`?app_id=` and `<uname>.en.aptoide.com/app`), historical version lookup, `filesize` + `md5sum` verification, and warnings for non-`TRUSTED` `malware.rank` builds.

---

## 4. Apple App Store Engine: `ipatool` (`engines/ipatool.py`)

Verified against `Kosthi/ipatool-rs 0.1.8` ([Kosthi/ipatool-rs](https://github.com/Kosthi/ipatool-rs), prebuilt SHA-256-locked releases across macOS/Linux/Windows).

- **Authentication & Secret Scrubbing**: Uses `ipatool auth status|login|revoke` backed by the OS Keychain (or `--keychain-passphrase` / `GRAPK_IPATOOL_KEYCHAIN_PASSPHRASE`). Grapk immediately scrubs `password` and `password_token` fields from `ipatool auth info --format json` output before returning diagnostics or manifests.
- **2FA Handling**: If Apple requests two-factor authentication, `grapk.py auth login` prompts interactively in a TTY or returns `GrapkAuthError` (`details.requires_2fa = true`) in `--json` mode so the user can re-run with `--auth-code <code>`.
- **Download & Patching**: Always supplies an explicit `.ipa` file path to `-o` (avoiding `Is a directory (os error 21)`), passes `--purchase` by default (`--no-purchase` to opt out), and verifies `Payload/*.app/Info.plist` + `SC_Info/*.sinf` via Python stdlib `zipfile` + `plistlib`.

---

## 5. iOS Device Pairing & IPA Installer: `pymobiledevice3` (`engines/ios_device.py`)

Verified against `pymobiledevice3 11.67.1` ([doronz88/pymobiledevice3](https://github.com/doronz88/pymobiledevice3)), managed inside an isolated virtualenv at `~/.grapk/tools/pymobiledevice3/11.67.1/venv/`.

- **Discovery**: `pymobiledevice3 usbmux list` (`NO_COLOR=1`) lists USB/Wi-Fi devices without triggering pairing.
- **Pairing**: `pymobiledevice3 lockdown info [--udid <UDID>]` verifies trust status; if unpaired, `pymobiledevice3 lockdown pair [--udid <UDID>]` prompts **"Trust This Computer"** + passcode on the iPhone.
- **Install**: `pymobiledevice3 apps install [--udid <UDID>] <file.ipa>` installs via `InstallationProxyService` (no `sudo` / iOS 17 developer tunnel required). Exposed via `grapk.py ios devices|pair|install` and optional `--install-device` / post-download interactive `[y/N]` prompt.
