<div align="center">

<img src="docs/brand/logo.svg" alt="Grapk logo" width="88">

# Grapk: Universal APK Grabber

### One AI skill for Android APKs and Apple App Store IPAs across Google Play, F-Droid, APKPure, Samsung Galaxy Store, APKCombo, APKMirror, Aptoide, and App Store.

**Ask for any app. Grapk routes to the right engine, verifies the files, and packages them cleanly.**

[![License: MIT](https://img.shields.io/badge/license-MIT-10B981?style=flat-square)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white)](#requirements)
[![Supported platforms: macOS, Windows, and Linux](https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-475569?style=flat-square)](skills/grapk/references/compatibility.md)
[![Agent skill](https://img.shields.io/badge/agent%20skill-SKILL.md-0F172A?style=flat-square)](skills/grapk/SKILL.md)

[Quick start](#quick-start) · [How Grapk works](#how-grapk-works) · [Split packaging](#split-packaging) · [FAQ](#faq) · [Documentation](#documentation)

<br />

<img src="docs/brand/session-preview.svg" alt="Grapk 3-step user flow" width="860" />

</div>

---

Need an Android APK without juggling different tools, store flags, or split-APK files? Invoke `/grapk` or ask your agent in plain words.

Grapk sits on top of native download engines — **[goopdl](https://villoh.github.io/goopdl/)** for Google Play, **[apkeep](https://github.com/EFForg/apkeep)** for F-Droid/APKPure/Huawei AppGallery, and **[ipatool-rs](https://github.com/Kosthi/ipatool-rs)** for Apple App Store `.ipa` files — plus a built-in extensible Python engine (**`GrapkAdapter`**) supporting **Samsung Galaxy Store**, **APKCombo**, **APKMirror**, and **Aptoide**. It detects the source deterministically, lets you choose packaging/platform/auth up front, checks SHA-256 and store digests, and saves everything neatly outside the skill folder.

The skill itself uses only the Python 3.9+ standard library. When `goopdl`, `apkeep`, `APKEditor`, `ipatool`, or `pymobiledevice3` (for USB iPhone pairing and `.ipa` installation) is missing, Grapk automatically detects your PC's OS/architecture and installs **version-locked** builds (`goopdl 2.0.4`, `apkeep 1.0.0`, `APKEditor 1.4.9`, `ipatool 0.1.8`, `pymobiledevice3 11.67.1` in an isolated venv) into `~/.grapk/tools/` (pass `--no-auto-install` to disable), and never silently switches to untrusted mirrors.

## Quick start

### Ask your agent to install it

Paste this into Google Antigravity, Claude Code, Codex, or Cursor:

```text
Install the Grapk skill from https://github.com/yusriltakeuchi/grapk.git into my personal skills directory
(Antigravity global: ~/.gemini/antigravity-cli/skills/grapk, Antigravity shared: ~/.gemini/skills/grapk,
Claude Code: ~/.claude/skills/grapk, Codex: ~/.codex/skills/grapk, Cursor: ~/.cursor/skills/grapk).
Clone to a temp folder, copy skills/grapk there, and run `grapk.py doctor --install` (or `grapk.py install`) to check and install version-locked dependencies if missing.
```

### Any agent, with the skills CLI

```bash
npx skills add yusriltakeuchi/grapk
```

Detects installed agents (Antigravity, Claude Code, Codex, Cursor, and more). Add `-g` to install globally.

### Claude Code, as a plugin

```text
/plugin install grapk --marketplace yusriltakeuchi/grapk
```

On Claude Code older than 2.1.275, run `/plugin marketplace add yusriltakeuchi/grapk`, then `/plugin install grapk@grapk`.

<details>
<summary><strong>Or install manually (engines, skill paths, and Antigravity plugin)</strong></summary>

1. **Install the native engines**:

```bash
uv tool install goopdl        # Google Play
brew install apkeep           # F-Droid, APKPure, alternative stores (or: cargo install apkeep)
```

2. **Copy or symlink the skill**:

```bash
git clone https://github.com/yusriltakeuchi/grapk.git
cd grapk

# Google Antigravity (recommended symlink so updates stay synced)
mkdir -p ~/.gemini/antigravity-cli/skills && ln -s "$PWD/skills/grapk" ~/.gemini/antigravity-cli/skills/grapk

# Or copy to your agent's skills directory
mkdir -p ~/.gemini/skills && cp -R skills/grapk ~/.gemini/skills/grapk          # Antigravity shared
mkdir -p ~/.claude/skills && cp -R skills/grapk ~/.claude/skills/grapk          # Claude Code
mkdir -p ~/.codex/skills && cp -R skills/grapk ~/.codex/skills/grapk            # Codex
mkdir -p ~/.cursor/skills && cp -R skills/grapk ~/.cursor/skills/grapk          # Cursor
```

Also supported: Antigravity plugin install (`agy plugin install .`), workspace-level `.agents/skills/grapk/`, and optional global CLI (`pip install -e .`).

</details>

### Use `/grapk`

Run `/grapk` (or `$grapk` in Codex), type the app name, package ID, or store link, and choose your preferred output format before the download starts:

```text
/grapk
```

Or ask directly:

```text
Download the latest WhatsApp from Play Store.
Cari Firefox di F-Droid lalu download versi terbarunya.
Download LocalSend sebagai 1 file .apks bundle.
```

### Use from the terminal (CLI)

```bash
python3 skills/grapk/scripts/grapk.py banner
python3 skills/grapk/scripts/grapk.py install
python3 skills/grapk/scripts/grapk.py doctor
python3 skills/grapk/scripts/grapk.py search "Spotify"
python3 skills/grapk/scripts/grapk.py search "WhatsApp" --source aptoide
python3 skills/grapk/scripts/grapk.py download com.spotify.music
python3 skills/grapk/scripts/grapk.py download org.mozilla.fennec_fdroid --source f-droid
python3 skills/grapk/scripts/grapk.py download org.fdroid.fdroid --source aptoide
python3 skills/grapk/scripts/grapk.py auth status --source app-store
python3 skills/grapk/scripts/grapk.py download com.yurani.fuelmeter --source app-store
python3 skills/grapk/scripts/grapk.py ios devices
python3 skills/grapk/scripts/grapk.py ios pair
python3 skills/grapk/scripts/grapk.py ios install ~/Downloads/Grapk/app-store/com.yurani.fuelmeter/latest/com.yurani.fuelmeter-latest.ipa
```

See [examples](docs/examples.md) for `--packaging bundle`, `--packaging merge`, `--arch tv`, `--extras`, and `bulk` queues.

## How Grapk works

Grapk never lets an AI guess which downloader to run. Routing follows a strict order: explicit `--source` → store URL → Google Play (`goopdl`) by default. Failures never fall back silently to APKPure.

<div align="center">
  <img src="docs/brand/routing-overview.svg" alt="Grapk deterministic engine routing and verification flow" width="860" />
</div>

## Supported Store Sources

| Store Source | `--source` ID | Engine | Search | Version History | Verification & Guards | Notes |
|---|---|---|---|---|---|---|
| **Google Play** *(default)* | `google-play` | `goopdl` (`2.0.4`) | Yes | Current rollout (`latest`) + exact code | Base + split SHA-256 via `--integrity-manifest` | Supports split APKs, OBB/extras, Android TV |
| **F-Droid** | `f-droid` | `apkeep` (`-d f-droid`) | Yes | Yes | F-Droid index signature verification | Official open-source catalog |
| **APKPure** | `apk-pure` | `apkeep` (`-d apk-pure`) | No | Yes | Local SHA-256 only; requires `--acknowledge-apkpure-risk` | Blocked unless user confirms EFF malware warning |
| **Huawei AppGallery** | `huawei-app-gallery` | `apkeep` (`-d huawei-app-gallery`) | No | Source-dependent | Local SHA-256 only | Available when advertised by installed `apkeep` (`1.0.0`) |
| **Samsung Galaxy Store** | `samsung-galaxy-store` | `grapk` (`GrapkAdapter`) | No | Latest stub for profile | `contentSize` check + local SHA-256 / `apksigner` | Samsung & stub-approved apps — see [Samsung Galaxy Store Guide](docs/samsung-galaxy-store.md) |
| **APKCombo** | `apk-combo` | `grapk` (`GrapkAdapter`) | Yes | Current release | `Content-Length` check + local SHA-256 / `apksigner` | Serves APK/XAPK directly via `apkcombo.com` |
| **APKMirror** | `apk-mirror` | `grapk` (`GrapkAdapter`) | Yes | Yes *(if unblocked)* | `Content-Length` check + local SHA-256 / `apksigner` | Fails honestly if gated by Cloudflare anti-bot challenge (`403`) |
| **Aptoide** | `aptoide` | `grapk` (`GrapkAdapter`) | Yes | Yes *(API v7)* | `filesize` + **MD5** check + local SHA-256 / `apksigner` | Warns if Aptoide `malware.rank` is not `TRUSTED` |
| **Apple App Store** | `app-store` | `ipatool` (`0.1.8`) | Yes | Yes *(requires Apple ID)* | Local SHA-256 + `Info.plist` + FairPlay `SC_Info/*.sinf` | Requires Apple ID Keychain or `grapk.py auth login` (+ 2FA) |

Unsupported stores (e.g. Uptodown) are rejected explicitly. See [Supported Sources](skills/grapk/references/supported-sources.md) for the full capability matrix and [Samsung Galaxy Store Guide](docs/samsung-galaxy-store.md) for the 38 live-verified Samsung packages and device profile flags.

## Split packaging

For Google Play apps distributed as split APKs, choose your output format with `--packaging`:

| Mode | Output | Play Signature Intact? | Extra Tools |
|---|---|---|---|
| `splits` *(default)* | Original `.apk` files + `adb install-multiple` command | ✅ Yes | None |
| `bundle` | Single `<pkg>-<ver>.apks` ZIP of unmodified APKs | ✅ Yes | None |
| `merge` *(opt-in)* | Single `.apk` (`--acknowledge-merge-resign`) | ❌ No (re-signed) | `APKEditor` + Java |

## FAQ

<details>
<summary><strong>Which agents are supported?</strong></summary>

- **Full execution**: Google Antigravity (`agy`), Claude Code, Codex, and Cursor.
- **Partial (sandboxed)**: Claude.ai (upload a ZIP of `skills/grapk/`; native binaries depend on sandbox limits).
- **Brainstorm only**: ChatGPT cannot execute local `goopdl` or `apkeep` binaries from an uploaded skill.

</details>

<details>
<summary><strong>Where are downloads saved?</strong></summary>

Outside the skill directory at `~/Downloads/Grapk/<source>/<package_id>/<version>/`, along with a secret-free `grapk-manifest.json` containing file sizes, local SHA-256 hashes, and verification status.

</details>

<details>
<summary><strong>Why does APKPure require confirmation?</strong></summary>

EFF's `apkeep` documentation warns that APKPure has previously modified Google Play apps and distributed malware. Grapk requires explicit user consent and `--acknowledge-apkpure-risk` before downloading from APKPure.

</details>

<details>
<summary><strong>Does a local SHA-256 prove an APK is authentic?</strong></summary>

No. Local SHA-256 only confirms the file did not corrupt after download. Google Play downloads additionally verify Base and Split APKs against Google's digests via `goopdl --integrity-manifest` (OBB/asset extras lack digest metadata).

</details>

## Documentation

- [Samsung Galaxy Store Guide](docs/samsung-galaxy-store.md): supported Samsung apps list, stub limits, and `--device-model` / `--sdk` / `--csc` flags.
- [Usage Examples](docs/examples.md): common commands for Google Play, F-Droid, APKPure, Aptoide, Apple App Store (`.ipa`), and iOS device install.
- [Architecture](docs/architecture.md): modules, engines, and safety boundaries.
- [Engine Reference](skills/grapk/references/engine-reference.md): `goopdl` and `apkeep` flags and exit codes.
- [Source Routing](skills/grapk/references/source-routing.md) & [Supported Sources](skills/grapk/references/supported-sources.md).
- [Security & Integrity](skills/grapk/references/security-and-integrity.md) & [Troubleshooting](skills/grapk/references/troubleshooting.md).

## Contributing & Testing

Run the deterministic standard-library test suite (mocked subprocesses and HTTP, no real APK downloads):

```bash
python3 -m unittest discover -s tests -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## License

[MIT](LICENSE). Not affiliated with Google Play, F-Droid, APKPure, or Huawei AppGallery.
