---
name: grapk
description: Universal Android APK & iOS IPA discovery, acquisition, and download orchestration using goopdl (Google Play), apkeep (F-Droid, APKPure), GrapkAdapter (Samsung Galaxy Store, APKCombo, APKMirror, Aptoide), and ipatool (Apple App Store). Use whenever the user wants to search, inspect metadata or versions, or download Android APKs, split APKs, `.apks` bundles, OBB/asset packs, or iOS/macOS `.ipa` files.
---

# Grapk

**Grapk** (`grapk`) orchestrates Android APK and Apple App Store IPA discovery, retrieval, packaging, and verification across multiple repositories behind one deterministic CLI wrapper: `scripts/grapk.py` (located next to this file).

Always invoke the bundled wrapper using its full path:

```bash
python3 <skill-dir>/scripts/grapk.py <command> ... --json
```

Never guess package IDs, version codes, architectures, or verification states. Do not construct raw `goopdl` or `apkeep` commands manually unless a capability is missing from `grapk.py` or troubleshooting explicitly requires inspecting an underlying engine.

---

## 0. Guided Interactive Flow (Easy UX)

The user should **never** have to remember `goopdl`, `apkeep`, architectures, or CLI flags. Always keep the flow interactive and guided:

### Step 0: MANDATORY PyFiglet welcome header on EVERY invocation (DO NOT SKIP)
**On the very first turn whenever Grapk is invoked** (whether `/grapk` starts empty, `/grapk <app>`, or a natural-language APK request):
1. **Before calling `ask_question` or printing any greeting**, run:
   ```bash
   python3 <skill-dir>/scripts/grapk.py banner --json
   ```
   (If the user already provided an app/package ID/URL, you may run `banner --json` in parallel with `search`/`info`, or right before it.)
2. **Immediately output the exact `banner` string** returned by `grapk.py banner --json` inside a ` ```text ... ``` ` code block at the very top of your visible message to the user—so the user always sees the PyFiglet ASCII art, installed Grapk version, author (`@yusriltakeuchi`), and repository URL (`https://github.com/yusriltakeuchi/grapk`) **before** any `ask_question` prompt or search/download output.
3. **Never** call `ask_question` on Turn 1 without first running `banner --json` and displaying the banner text in chat.

### Step 1: Ask for input when `/grapk` starts empty
If the user invokes `/grapk` without specifying an app yet:
- First complete **Step 0** (run `grapk.py banner --json` and output the banner text).
- **Do NOT run `doctor` or print technical diagnostics.**
- Prompt the user for what they want to download (application name, package ID, or store URL).
- If your agent UI has an interactive question/picker tool (such as `ask_question`), show only **generic workflow options** alongside the write-in input—never hardcode specific example apps (like WhatsApp or LocalSend) as menu options:
  - `Search Google Play by app name (Recommended)`
  - `Download by package ID or store link`
  - `Search F-Droid by app name`
  - `Check environment & dependencies`

### Step 2: Resolve candidates & offer clear options BEFORE downloading
Once the user enters an app request (for example `"download apk com.yurani.fuelmeter"` or `"WhatsApp"`):
1. **If it is an app name** (not a package ID or URL), run `search` first and let the user pick the matching candidate (using your interactive picker or a short numbered list).  
2. **Before running `download`**, unless the user already stated their exact preferences in the prompt, ask **one concise interactive multi-choice step** (via `ask_question` if available, or numbered choices):
   - **For Android targets**:
     - **Output format** (especially when Google Play split APKs apply):
       - `Split APKs asli (Recommended)` — unmodified files + `adb install-multiple` (`--packaging splits`)
       - `1 file .apks bundle` — single unmodified archive, preserves Play verification (`--packaging bundle`)
       - `1 file .apk tunggal (merge & re-sign)` — requires `APKEditor`, voids Play signature (`--packaging merge --acknowledge-merge-resign`)
     - **Target device** (only when not stated; default `ARM64` highlighted):
       - `Android Phone / Tablet (ARM64 - Recommended)` (`arm64`)
       - `Android TV` (`tv`)
       - `Auto-detect via connected ADB device` (`auto`)
   - **For Apple App Store (`.ipa`, `--source app-store` / `apps.apple.com`) targets — MANDATORY pre-flight auth & option prompt**:
     1. First run `python3 <skill-dir>/scripts/grapk.py auth status --source app-store --json` (and ensure `ipatool` is installed/detected).
     2. Prompt the user up front before running `download` or `versions`:
        - **Apple ID authentication method**:
          - `Gunakan sesi Keychain Apple ID yang sudah login (Recommended)` *(if `logged_in: true`)* — reuses saved `ipatool` OS Keychain / `--keychain-passphrase` session
          - `Login Apple ID baru via prompt Email & Password (+ kode 2FA)` — runs `grapk.py auth login --email <email>` (prompts password safely via stdin/TTY, then asks for 6-digit Apple 2FA code if `requires_2fa: true`)
        - **Target Apple platform**: `iphone` *(Recommended)*, `ipad`, or `macos` (`--platform`).
        - **Free license claim (`--purchase`)**: Claim free `$0.00` App Store license automatically (`Recommended` default) or `--no-purchase` for previously purchased apps only.
   - **Source** (only ask if ambiguous; default **Google Play** unless a store name/URL was given).
3. **Then run `download`** using the user's selected options—do **not** download split APKs first and ask about `.apks` or `merge` afterward.
4. **Sandbox handling**: If the current agent environment is sandboxed and blocks `~/Downloads/Grapk` or network tools inside the sandbox, ask once to run outside the sandbox or pass `--output ./downloads` inside the workspace.

---

## 1. Environment & Dependency Check

Run diagnostics **only** when the user asks to check setup/environment, or when troubleshooting an engine error:

```bash
python3 <skill-dir>/scripts/grapk.py doctor --json
python3 <skill-dir>/scripts/grapk.py install --json
```

- When `goopdl`, `apkeep`, `APKEditor` (for `--packaging merge`), `ipatool` (for `--source app-store`), or `pymobiledevice3` (for iOS pairing & `.ipa` install) is missing, `grapk.py` automatically detects the host PC OS/CPU architecture and installs **version-locked** releases into `~/.grapk/tools/` (`goopdl 2.0.4`, `apkeep 1.0.0`, `APKEditor 1.4.9`, `ipatool 0.1.8`, `pymobiledevice3 11.67.1` in an isolated venv), outside the skill folder.
- Pass `--no-auto-install` (or set `GRAPK_AUTO_INSTALL=0`) when running in strict offline/pre-provisioned environments, or `--prefer-managed` to prioritize the locked cache over `PATH`.
- Never run `goopdl auth logout` or print credentials/tokens (`password`, `password_token`). Use `grapk.py auth status|login|logout` safely when managing Apple ID App Store sessions.

---

## 2. Deterministic Source Routing Policy

Grapk resolves sources in strict priority order:

1. Explicit `--source` provided by the user (`google-play`, `f-droid`, `apk-pure`, `samsung-galaxy-store`, `apk-combo`, `apk-mirror`, `aptoide`, `app-store`, another verified `apkeep` source, or a registered `GrapkAdapter` custom source).
2. Recognizable store URL (`play.google.com`, `f-droid.org`, `apkpure.com`, `appgallery.huawei.com`, `galaxystore.samsung.com`, `apps.samsung.com`, `apkcombo.com`, `apkmirror.com`, `aptoide.com`, `apps.apple.com`, `itunes.apple.com`).
3. Explicit source configuration in the current request.
4. Default to **Google Play** (`goopdl`) when only an app name or package ID is given.

**Hard routing rules:**
- Google Play always routes to `goopdl`. Never silently fall back to `apkeep` for Google Play.
- Registered custom providers (`samsung-galaxy-store`, `apk-combo`, `apk-mirror`, `aptoide`) route to `GrapkAdapter` (`engine: grapk`). If `apkmirror.com` responds with a Cloudflare anti-bot challenge, report the block honestly without bypassing it.
- Apple App Store (`app-store`, `apps.apple.com`, `itunes.apple.com`) always routes to `IpatoolAdapter` (`engine: ipatool`).
- `apkeep` sources (`f-droid`, `apk-pure`, `huawei-app-gallery`) always route to `apkeep` with an explicit `-d <source>`.
- If a source fails, **never** silently switch to another source (e.g., never fall back from Google Play to APKPure).
- Reject unsupported repositories (e.g., Uptodown) honestly.

Read [references/source-routing.md](references/source-routing.md) for the full routing matrix.

---

## 3. Discovery, Info & Version Inspection

### Search by application name
- **Google Play** (default) and **F-Droid** (`--source f-droid`) support search:
  ```bash
  python3 <skill-dir>/scripts/grapk.py search "Spotify" --json
  python3 <skill-dir>/scripts/grapk.py search "Firefox" --source f-droid --json
  ```
- When multiple candidates match, present the candidate table (Name, Package ID, Store URL) and ask the user to confirm before downloading.
- `apkeep` has no universal search for `apk-pure` or other non-F-Droid sources; ask the user for the exact package ID or store URL.

### Application info & versions
- Metadata inspection:
  ```bash
  python3 <skill-dir>/scripts/grapk.py info com.spotify.music --json
  ```
- Newest Google Play rollout probing (`goopdl latest`) vs ordinary `info`:
  ```bash
  python3 <skill-dir>/scripts/grapk.py latest com.whatsapp --json
  ```
- Historical versions (`f-droid`, `apk-pure`) or split list (`google-play`):
  ```bash
  python3 <skill-dir>/scripts/grapk.py versions org.mozilla.fennec_fdroid --source f-droid --json
  ```
- Pre-download split & ABI delivery inspection (Google Play):
  ```bash
  python3 <skill-dir>/scripts/grapk.py inspect-delivery com.whatsapp --version 231205015 --arch arm64 --json
  ```

---

## 4. Mandatory Security Gates

### APKPure security gate
EFF's `apkeep` documentation warns that APKPure has previously modified Google Play apps and distributed malware.
- **Never** pass `--acknowledge-apkpure-risk` silently.
- Before downloading from APKPure, show the warning clearly and ask for explicit confirmation:
  > APKPure is an unofficial source. EFF's apkeep documentation warns that applications distributed through APKPure have previously been modified and associated with malware. Do you want to continue downloading from APKPure?
- Only after explicit user consent, run `download` with `--source apk-pure --acknowledge-apkpure-risk`.
- Version listing (`versions ... --source apk-pure`) may run without this acknowledgment.

Read [references/security-and-integrity.md](references/security-and-integrity.md) for full rules.

---

## 5. Architecture Selection

- Supported targets: `arm64`, `armv7`, `x86`, `x86_64`, `tv` (Google Play/`goopdl` only), or `auto` (inspects connected ADB device ABI if one device is attached).
- Architecture always describes the **target Android device**, never the user's Mac/PC CPU.
- Default to `arm64` when unspecified, and clearly disclose `(defaulted)` in the final report.
- Use `--arch tv` for Android TV requests.

---

## 6. Selectable Split-APK Packaging Options

For apps distributed as split APKs (common on Google Play), Grapk supports three selectable output modes via `--packaging`:

1. **`splits` (default)**: Keeps all unmodified original base and split `.apk` files in one version folder (`~/Downloads/Grapk/<source>/<pkg>/<version>/`), preserves Google Play signatures & SHA-256 digests, and outputs the `adb install-multiple` command.
2. **`bundle` (Option A — single `.apks` container)**: Packages the unmodified original split APKs into a single `<pkg>-<version>.apks` ZIP file without modifying or re-signing any APK, keeping Google Play integrity verification intact.
3. **`merge` (Option B — opt-in single universal `.apk`)**: Merges split APKs into one universal `.apk` using an external `APKEditor` binary/JAR (`--apkeditor-jar` or `GRAPK_APKEDITOR_JAR` + Java). **Only use when the user explicitly chooses to merge**, explain that merging repackages/re-signs the APK and voids original Google Play signatures/digests, and pass `--acknowledge-merge-resign`.

When a user asks for a single file or downloads a split-APK app, let them pick between keeping original `splits`, creating an unmodified `.apks` `bundle`, or opt-in `merge` (if `APKEditor` is available).

---

## 7. Executing Downloads & Bulk Queues

```bash
# Default Google Play download (includes split APKs + integrity verification)
python3 <skill-dir>/scripts/grapk.py download com.spotify.music --json

# Single .apks bundle without modifying APKs (Option A)
python3 <skill-dir>/scripts/grapk.py download org.localsend.localsend_app --packaging bundle --json

# Opt-in merged single .apk after user confirmation (Option B)
python3 <skill-dir>/scripts/grapk.py download org.localsend.localsend_app --packaging merge --acknowledge-merge-resign --json

# Base APK only, or full game with OBB/asset packs
python3 <skill-dir>/scripts/grapk.py download com.example.app --no-splits --json
python3 <skill-dir>/scripts/grapk.py download com.example.game --splits --extras --json

# F-Droid exact version
python3 <skill-dir>/scripts/grapk.py download org.mozilla.fennec_fdroid --source f-droid --version 161.0.0 --json

# Bulk queue (independent routing, bounded concurrency, continues on partial failure)
python3 <skill-dir>/scripts/grapk.py bulk com.whatsapp org.mozilla.fennec_fdroid --json
```

- Downloads are always saved outside the skill directory (default `~/Downloads/Grapk/`).
- Do not install downloaded APKs onto a connected ADB device unless the user explicitly asks.
- **Post-Download iOS Device Install Prompt (`.ipa` targets):** After downloading an `.ipa` file (unless `--install-device` was already passed), **always ask the user cleanly** (via `ask_question` or numbered choice) whether they want to install it onto a connected iPhone/iPad via `pymobiledevice3` or just keep the `.ipa`:
  - `Tidak, simpan file .ipa saja` -> finish immediately.
  - `Ya, hubungkan, pairing, dan install ke iPhone/iPad (pymobiledevice3)` -> run `grapk.py ios devices --json` -> if pairing is needed, instruct the user to unlock their iPhone and tap **"Trust This Computer"**, run `grapk.py ios pair [--udid ...] --json` -> then install with `grapk.py ios install <ipa_path> [--udid ...] --json`.

---

## 8. Final Report Format

Match the user's language (use Indonesian when the user writes in Indonesian). Report only verified fields from `--json` output:

```markdown
**Download completed**

- Application: <name>
- Package ID: <package_id>
- Source: <source name>
- Engine: <goopdl | apkeep>
- Version: <version_name>
- Version code: <version_code>
- Architecture: <arch>
- Packaging mode: <splits | bundle | merge>
- Files downloaded:
  - <file> (<size>, sha256 <prefix>..., <verified/repackaged/unverified-source>)
- Total size: <total size>
- Verification status: <honest summary of local SHA-256, source digest, and optional APK inspection>
- Download location: <directory path>
- Manifest: <grapk-manifest.json path>
```

When split APKs are required, include the exact `adb install-multiple` command from `install_command` and never claim the base APK alone is installable.

## Reference Guides

- [Engine Reference](references/engine-reference.md) — Verified `goopdl` and `apkeep` flags, outputs, and exit codes.
- [Source Routing](references/source-routing.md) — Deterministic URL/alias rules and fallback policy.
- [Security & Integrity](references/security-and-integrity.md) — APKPure warning, token dispenser notes, and 7-tier verification.
- [Supported Sources](references/supported-sources.md) — Per-repository capabilities and honest limitations.
- [Troubleshooting](references/troubleshooting.md) — Exit codes, HTTP 429, token pool locks, and error recovery.
- [Compatibility](references/compatibility.md) — Cross-agent installation paths and OS portability.
