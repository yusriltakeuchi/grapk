# MASTER BUILD PROMPT — Grapk

## Universal APK Grabber & Download Orchestration Agent Skill

You are a senior AI agent infrastructure engineer, Python developer, CLI integration specialist, and Agent Skills architect.

Your task is to design and build a complete, production-quality, cross-agent Agent Skill named **Grapk**.

Grapk is a universal Android application discovery, APK acquisition, and download orchestration skill.

It combines two independent download engines:

1. **goopdl** — the primary engine for Google Play Store.
2. **apkeep** — the engine for supported non-Google Play sources, especially APKPure and F-Droid.

Grapk is not another APK downloader implementation. It is an intelligent orchestration layer that understands user intent, resolves application sources, selects the correct engine, executes downloads, manages versions and architectures, validates results, and presents a consistent experience regardless of the underlying backend.

The final result must be a complete, installable Agent Skill repository inspired by the architecture, quality, documentation, and cross-agent compatibility of:

https://github.com/M-Julius/brand-kickstart

Do not simply copy its implementation. Use its product philosophy and repository organization as inspiration.

---

# 1. PRODUCT IDENTITY & BRANDING

**Product name:** Grapk

**Skill ID:** `grapk`

**Repository name:** `grapk`

**CLI name:** `grapk`

**Tagline:** Universal APK Grabber & Download Orchestrator.

**Description:**

Grapk intelligently discovers, retrieves, and downloads Android applications from multiple supported repositories using specialized download engines. It automatically routes Google Play requests to goopdl and supported alternative repositories to apkeep.

### Branding rules

Brand capitalization is important.

Always use:

- Grapk
- `grapk`
- `grapk`

Never use:

- GrAPK
- GRAPK
- GrapK
- GrApK

The official product branding is **Grapk**.

Use lowercase `grapk` for technical identifiers, commands, repository names, directory names, package names, and skill IDs.

Use `Grapk` for human-readable product references, documentation headings, README content, CLI branding, and user-facing messages.

### Core philosophy

- One skill.
- Multiple download engines.
- Intelligent source detection.
- Consistent user experience.
- Reliable download handling.
- Transparent verification.
- No unnecessary manual engine selection.

The user should not need to understand goopdl or apkeep to use Grapk.

Example interaction:

User:

> Download the latest version of Spotify for Android.

Grapk should understand the request, identify Google Play as the default source, search or resolve the package ID, retrieve application information, select the appropriate version and architecture, download the required APK components, validate the resulting files, and report the final locations.

Another example:

User:

> Download Firefox from F-Droid.

Grapk should automatically route the request to apkeep with the F-Droid source configuration.

The experience must feel like using one intelligent downloader rather than two unrelated CLI applications.

---

# 2. AUTHORITATIVE REFERENCES

Before implementation, thoroughly investigate the following official documentation and repositories.

## Primary engine: goopdl

Project:

https://villoh.github.io/goopdl/

Command reference:

https://villoh.github.io/goopdl/docs/commands/

Installation:

https://villoh.github.io/goopdl/docs/installation/

Authentication:

https://villoh.github.io/goopdl/docs/authentication/

Python library:

https://villoh.github.io/goopdl/docs/python-library/

Repository:

https://github.com/Villoh/goopdl

Important capabilities to investigate and use:

- `search`
- `info`
- `latest`
- `inspect-delivery`
- `download`
- `fast-download`
- `list-splits`
- `profiles`
- `auth status`
- `auth token`
- `--integrity-manifest`
- Architecture selection.
- Version selection.
- Regional variants.
- Split APKs.
- OBB files.
- Play Asset Delivery.
- Device profiles.
- Authentication and token management.

Do not assume every feature or argument remains unchanged. Inspect the current installed version's `--help` output and the official documentation before implementing command adapters.

## Secondary engine: apkeep

Repository:

https://github.com/EFForg/apkeep

Main usage:

https://github.com/EFForg/apkeep/blob/master/USAGE

APKPure:

https://github.com/EFForg/apkeep/blob/master/USAGE-apkpure.md

F-Droid:

https://github.com/EFForg/apkeep/blob/master/USAGE-fdroid.md

Google Play:

https://github.com/EFForg/apkeep/blob/master/USAGE-google-play.md

Investigate:

- Supported download sources.
- Package ID and version syntax.
- Version listing.
- Architecture options.
- Parallel download configuration.
- Output directory behavior.
- Source-specific options.
- Authentication requirements.
- Known limitations.
- Exit codes and failure behavior.

**Important:** apkeep's source identifiers are not interchangeable with human-readable store names. Verify the exact identifiers from its current documentation or `apkeep --help`.

Documented identifiers to investigate include:

- `apk-pure`
- `f-droid`
- `google-play`

Do not invent additional source IDs.

---

# 3. ENGINE ROUTING — MOST IMPORTANT REQUIREMENT

Implement a deterministic routing system.

Never let the AI arbitrarily select an engine.

The routing logic must be implemented in code and documented in the skill.

## Routing rules

| Requested source | Engine | Source configuration |
|---|---|---|
| Google Play | goopdl | Google Play |
| APKPure | apkeep | `apk-pure` |
| F-Droid | apkeep | `f-droid` |
| Other supported apkeep source | apkeep | Verified source ID |
| Unknown source | None | Explain unsupported source |

### Google Play routing

Google Play must always use goopdl as the primary engine.

Examples:

- Download from Google Play.
- Download from Play Store.
- Download using a Google Play URL.
- Download by package ID when no other source is specified.
- Search for an application in Google Play.
- Find the newest Google Play version.

Use goopdl's native search, metadata, version, delivery inspection, and download features.

Do not use apkeep for normal Google Play requests.

An optional Google Play fallback through apkeep may be documented as an advanced feature, but it must be disabled by default and must never happen silently. It requires the user to explicitly request the fallback and configure its required authentication.

### Non-Google Play routing

Use apkeep for supported alternative sources.

Examples:

- F-Droid.
- APKPure.
- Other sources only when officially supported by the installed apkeep version.

Always pass an explicit source argument to apkeep.

Never omit the source argument because apkeep defaults to Google Play. This is essential to prevent accidental routing to the wrong backend.

### Source detection priority

Resolve source using this priority:

1. Explicit source provided by the user.
2. Recognizable marketplace URL.
3. Explicit source configuration in the current request.
4. Default to Google Play when the user gives only an application name or package ID.

When the source is ambiguous, explain the assumption or ask one concise question.

Never claim that a repository is supported simply because its website is accessible.

---

# 4. CORE USER CAPABILITIES

Grapk must support the following workflows.

## A. Application discovery

Users should be able to search applications by name.

For Google Play:

Use:

`goopdl search "application name"`

Use the available limit option when appropriate.

Present the search results in a clear table containing available fields:

- Application name.
- Package ID.
- Developer.
- Version, when available.
- Rating, when available.
- Download count, when available.
- Store URL.

Never invent missing metadata.

When multiple applications have similar names, show the candidates and ask the user to choose rather than guessing.

For non-Google Play sources, investigate reliable source-specific discovery methods.

Important limitation:

apkeep primarily accepts application identifiers, not a universal search query.

Do not pretend apkeep has a generic search command.

For F-Droid, investigate its official application catalog or metadata index as a possible discovery source.

For APKPure, use a verifiable application page or package identifier.

If reliable discovery is unavailable, ask for the package ID or an application link.

Always distinguish:

- Search result.
- Verified package ID.
- Confirmed application identity.

## B. Application information

Provide an application information workflow.

For Google Play, use:

`goopdl info PACKAGE_ID`

Where useful, inspect the raw metadata output.

Display available information:

- Application name.
- Package ID.
- Developer.
- Version name.
- Version code.
- Rating.
- Downloads.
- Store URL.

For apkeep sources, use its version-listing capability and documented metadata mechanisms where available.

Do not fabricate metadata fields that a source cannot provide.

## C. Latest version discovery

For Google Play:

Use:

`goopdl latest PACKAGE_ID`

The latest command should be used when the user explicitly asks for the newest version Google Play is currently rolling out.

Understand the distinction between:

- Latest version reported by ordinary application metadata.
- Newest version code found by goopdl's multi-profile probing.
- An exact version requested by the user.

Do not confuse these concepts.

For supported apkeep sources:

Use:

`apkeep -l -a PACKAGE_ID -d SOURCE`

When the user selects a version, use apkeep's documented `PACKAGE_ID@VERSION` convention if supported by the selected source.

Never claim that every source provides historical versions.

## D. Download APK

Support:

- Latest version.
- Specific version code.
- Specific version name.
- Specific architecture.
- Base APK.
- Split APKs.
- Optional OBB files.
- Optional Play Asset Delivery files.
- Custom destination folder.

Google Play default download behavior:

- Prefer a complete installable application package.
- Include split APKs by default.
- Do not download OBB or additional asset packs unless requested or clearly required by the user's request.
- Use the user's requested version and architecture.
- Prefer verified downloads through goopdl's integrity manifest mechanism.

Example:

`goopdl download com.spotify.music --splits --integrity-manifest /path/to/integrity.json -o /path/to/output`

Use the actual installed CLI syntax, not blindly copied examples.

When the user only needs a single base APK, allow an explicit base-only mode.

When the user wants a full game package, allow the additional extras option and explain that it may significantly increase download size.

## E. Architecture selection

Support goopdl architectures:

- `arm64`
- `armv7`
- `x86`
- `x86_64`
- `tv`

Architecture should refer to the target Android device, not the computer running Grapk.

Default to ARM64 when the user provides no architecture and there is no better device information.

Clearly disclose this default in the final result.

When ADB is available and an Android device is connected, optionally inspect the target device ABI if the user is asking for a compatible download.

Never assume the Mac or PC CPU architecture represents the target Android device.

Use goopdl's delivery inspection feature where useful:

`goopdl inspect-delivery PACKAGE_ID --version VERSION_CODE --arch ARCH --json`

For apkeep, translate architecture names to the source-specific format only after verifying its current documentation.

Never blindly pass goopdl architecture identifiers to apkeep.

## F. Version management

Allow:

- Latest available version.
- Exact version code.
- Exact version name.
- List available versions.
- Compare version information.
- Re-download an older version.

Before a version-specific download, verify that the version is available through the selected source.

Do not fabricate a version number.

## G. Bulk download

Allow a list of package IDs or application requests.

For bulk operations:

- Resolve each application independently.
- Detect its source independently.
- Select the correct engine for each item.
- Report successful and failed downloads separately.
- Do not stop the entire queue because one application fails.
- Apply reasonable concurrency limits.
- Respect source rate limits.
- Never overwhelm token dispensers or repository services.

For goopdl, investigate its `fast-download` command.

Use `fast-download` only when its intended use case is appropriate, such as explicitly requested high-volume automated fetching.

Do not automatically use it for ordinary interactive downloads.

---

# 5. APKPURE SECURITY REQUIREMENT

This is a mandatory requirement.

EFF's apkeep documentation explicitly warns that APKPure has been found modifying applications available on Google Play and distributing malware.

APKPure must therefore be treated as an untrusted source.

The apkeep implementation requires:

`acknowledge_dangers=true`

before downloading from APKPure.

Grapk must implement an additional user-facing consent step.

Example:

> APKPure is an unofficial source. EFF's apkeep documentation warns that applications distributed through APKPure have previously been modified and associated with malware.
>
> Do you want to continue downloading from APKPure?

Requirements:

- Never silently enable `acknowledge_dangers=true`.
- Never hide the warning.
- Never automatically switch to APKPure when Google Play fails.
- Require explicit acknowledgment before executing an APKPure download.
- Include the source in the final download report.
- Do not describe APKPure downloads as verified Google Play originals.

Version listing may be performed without the APKPure danger acknowledgment when supported by apkeep.

F-Droid should use the official F-Droid repository configuration and preserve its repository verification behavior.

Never disable repository signature verification by default.

Document the security differences between the supported sources.

---

# 6. UNIFIED DOWNLOAD ORCHESTRATION

Both engines have different command formats and capabilities.

Grapk must hide those differences behind a unified interface.

Implement a source resolver and engine router.

Conceptual flow:

User Request
    |
    v
Intent & Input Resolver
    |
    v
Source Detection
    |
    +-----------------------+
    |                       |
Google Play             Other Supported
    |                       |
    v                       v
goopdl Adapter           apkeep Adapter
    |                       |
    +-----------+-----------+
                |
                v
       Unified Download Manager
                |
                v
       Integrity & Metadata Check
                |
                v
            Final Report

The following operations should have consistent interfaces:

- Search.
- Inspect application.
- List versions.
- Find latest version.
- Inspect delivery.
- Download.
- Validate files.
- Generate download metadata.

Not every engine needs to support every operation.

When an operation is unsupported by an engine, report that limitation rather than creating fake functionality.

---

# 7. UNIFIED CLI

Create a lightweight Python CLI wrapper named Grapk.

The AI Skill should be able to invoke one predictable interface regardless of the selected engine.

Suggested commands:

### Diagnostics

`python3 scripts/grapk.py doctor`

Check:

- Python version.
- goopdl availability.
- goopdl version.
- apkeep availability.
- apkeep version.
- Current working directory permissions.
- Download directory permissions.
- Optional Android utilities.

Provide actionable diagnostics.

Do not automatically install missing binaries.

### Search

`python3 scripts/grapk.py search "Spotify"`

Optional source selection:

`python3 scripts/grapk.py search "Firefox" --source f-droid`

### Application information

`python3 scripts/grapk.py info com.spotify.music`

### Latest version

`python3 scripts/grapk.py latest com.spotify.music`

### Version listing

`python3 scripts/grapk.py versions org.example.app --source f-droid`

### Download

`python3 scripts/grapk.py download com.spotify.music`

### Explicit source

`python3 scripts/grapk.py download org.example.app --source f-droid`

### APKPure

`python3 scripts/grapk.py download com.example.app --source apk-pure --acknowledge-apkpure-risk`

### Target architecture

`python3 scripts/grapk.py download com.example.app --arch arm64`

### Exact version

`python3 scripts/grapk.py download com.example.app --version 123456 --arch arm64`

### Full package

`python3 scripts/grapk.py download com.example.app --splits --extras`

### Custom output location

`python3 scripts/grapk.py download com.example.app --output ~/Downloads/MyApps`

Implement the actual argument definitions consistently.

The commands above are illustrative specifications, not permission to invent engine arguments.

Support both human-readable and machine-readable output.

Use `--json` for structured output.

The JSON schema should remain consistent across commands and engines.

---

# 8. ENGINE ADAPTERS

Implement isolated adapters.

Suggested organization:

`scripts/grapk_lib/engines/goopdl.py`

Responsibilities:

- Detect executable.
- Query version.
- Build commands.
- Search applications.
- Inspect metadata.
- Find latest version.
- Inspect delivery.
- List splits.
- Execute downloads.
- Capture exit status and diagnostics.
- Interpret known exit codes.
- Preserve raw output for troubleshooting.

`scripts/grapk_lib/engines/apkeep.py`

Responsibilities:

- Detect executable.
- Query version.
- Discover supported source identifiers.
- Validate requested source.
- List versions.
- Build source-specific download commands.
- Handle application version syntax.
- Configure architecture options correctly.
- Execute downloads.
- Capture output and errors.
- Interpret failures.

Do not duplicate functionality unnecessarily.

Always prefer native engine capabilities when available.

Never reimplement Google Play authentication or APK delivery if goopdl already provides the required feature.

Never reimplement apkeep's source-specific behavior unless an actual integration gap requires it.

---

# 9. PROCESS EXECUTION AND RELIABILITY

The CLI adapter must be safe and portable.

Mandatory implementation rules:

- Use Python `subprocess.run` with argument arrays.
- Never use `shell=True` for user-controlled values.
- Validate package IDs and version inputs.
- Sanitize output paths.
- Handle timeout and interruption.
- Capture stdout and stderr separately.
- Preserve useful diagnostics.
- Avoid printing secrets.
- Avoid excessive retries.
- Use appropriate exit codes.
- Never delete a user's existing download files without explicit permission.

Use Python's standard library wherever practical.

Avoid requiring a large framework.

The preferred minimum runtime is Python 3.9+.

Keep the project portable across:

- macOS.
- Linux.
- Windows.

Do not assume a Unix shell exists.

Use `pathlib` and platform-independent path handling.

---

# 10. DOWNLOAD DIRECTORY AND FILE MANAGEMENT

Never save downloads inside the installed skill directory.

Default location:

`~/Downloads/Grapk/`

Suggested organization:

downloads/
    google-play/
        spotify/
            123456/
                base.apk
                splits/
                integrity.json
                grapk-manifest.json

    f-droid/
        firefox/
            123456/
                app.apk
                grapk-manifest.json

    apk-pure/
        example-app/
            123456/
                app.apk
                grapk-manifest.json

Adapt the exact layout to the actual filename structure produced by each engine.

Requirements:

- Preserve all original APK and split filenames.
- Never rename split files unnecessarily.
- Avoid overwriting previous downloads.
- Create destination directories safely.
- Keep source-specific artifacts together.
- Do not merge, repackage, resign, or modify downloaded APK files.
- Do not delete existing files automatically.

Allow the user to override the output location.

---

# 11. INTEGRITY AND VERIFICATION

A successful process exit does not automatically mean that every artifact is fully verified.

Grapk must distinguish:

1. Download completed.
2. File exists.
3. File is non-empty.
4. Local SHA-256 computed.
5. Source-provided digest verified.
6. Package metadata inspected.
7. Android signing certificate inspected.

For Google Play:

Use goopdl's `--integrity-manifest` functionality when supported.

Prefer Google's SHA-256 digest verification.

Be transparent that goopdl's documented digest coverage applies to Base APK and split APKs. OBB files and asset packs may not have equivalent digest metadata.

For apkeep:

Calculate a local SHA-256 for every downloaded artifact.

Do not describe a locally calculated SHA-256 as proof that the file is authentic.

Where available, optionally inspect:

- Package name.
- Version name.
- Version code.
- Minimum SDK.
- Target SDK.
- Supported ABI.
- APK signing certificate fingerprint.

Optional Android inspection tools may include:

- `aapt`
- `aapt2`
- `apkanalyzer`
- `apksigner`

They must be optional.

Do not require users to install Android Studio or the Android SDK merely to download APK files.

If an inspection utility is unavailable, mark that field as not inspected.

Do not claim a certificate is trusted unless it has been compared against a legitimate known reference.

---

# 12. DOWNLOAD MANIFEST

Every successful Grapk download should produce a standardized `grapk-manifest.json`.

Suggested schema:

{
  "schema_version": 1,
  "tool": "Grapk",
  "source": {
    "name": "Google Play",
    "engine": "goopdl"
  },
  "application": {
    "name": "Spotify",
    "package_id": "com.spotify.music",
    "version_name": "unknown",
    "version_code": "unknown"
  },
  "target": {
    "architecture": "arm64",
    "platform": "Android"
  },
  "download": {
    "completed_at": "ISO-8601 timestamp",
    "files": [
      {
        "name": "base.apk",
        "size_bytes": 0,
        "sha256": "hex digest",
        "source_verified": true
      }
    ]
  },
  "verification": {
    "download_complete": true,
    "source_digest_verified": true,
    "package_metadata_inspected": false,
    "signature_inspected": false
  }
}

This is an illustrative schema.

Implement a real, validated schema that handles multiple artifacts, versions, architectures, and source-specific verification differences.

Do not include:

- Authentication tokens.
- OAuth credentials.
- Passwords.
- Cookies.
- Private download URLs.
- Sensitive request headers.

Do not log secrets.

---

# 13. FAILURE HANDLING

Grapk must understand the difference between engine failures.

For goopdl, investigate and map its documented exit codes.

Examples include:

- `0`: successful operation.
- `1`: general error.
- `2`: invalid input or configuration.
- `3`: authentication failure or token-related issue.
- `4`: requested version unavailable.
- `5`: rate limiting.

Important operational behavior:

- Google Play HTTP 429: respect the engine's retry behavior.
- Token dispenser errors: avoid repeated requests.
- Authentication errors: report the active authentication mode without revealing credentials.
- Invalid version: explain the version is unavailable.
- Architecture mismatch: suggest a compatible target architecture.
- Concurrent token pool lock: wait for the current operation rather than creating a retry storm.

For apkeep:

- Distinguish unsupported source.
- Distinguish application not found.
- Distinguish version unavailable.
- Distinguish repository/network errors.
- Distinguish invalid configuration.
- Distinguish authentication errors where applicable.

Do not blindly retry all failures.

Retry only transient failures.

Never repeat downloads endlessly.

Provide a concise diagnosis and next step.

---

# 14. AUTHENTICATION AND CREDENTIAL SAFETY

Google Play primary authentication should use goopdl's default anonymous authentication whenever possible.

goopdl retrieves anonymous tokens through Aurora Store's token dispenser.

Users do not need to enter a personal Google account for the normal Grapk workflow.

However:

- Explain that anonymous authentication depends on an external token dispenser.
- Do not claim that it is an official Google API.
- Never expose token contents.
- Do not store tokens inside the Grapk repository.
- Do not place tokens in generated manifests.
- Never print authentication variables in logs.
- Never read private browser cookies manually.
- Never silently switch authentication modes.
- Do not run `goopdl auth logout` automatically.
- Do not erase the engine's existing authentication configuration.

Allow advanced users to configure goopdl's optional account authentication themselves.

If apkeep's optional Google Play authentication is implemented, follow its official OAuth/AAS or AUTH token documentation. Keep it optional and disabled by default.

Use environment variables or the engine's documented credential storage mechanisms. Do not hardcode credentials.

---

# 15. SKILL INTERACTION DESIGN

The `SKILL.md` must contain clear and concise instructions for the AI agent.

It should tell the agent:

1. When to activate Grapk.
2. How to interpret download requests.
3. How to resolve application identity.
4. How to detect source.
5. How to route the request.
6. How to inspect versions.
7. How to select architecture.
8. How to execute the download wrapper.
9. How to validate results.
10. How to report the result.

The AI must not independently reconstruct complicated commands when the Grapk CLI already supports the operation.

Prefer the unified Grapk wrapper.

Call underlying engine CLIs directly only when a capability is not yet exposed by the wrapper or when troubleshooting requires it.

Always follow the current local skill scripts and references.

### Interaction examples

**Example 1: Google Play**

User:

> Download the latest WhatsApp from Play Store.

Expected behavior:

- Resolve the Google Play application.
- Confirm the package ID.
- Find the latest rollout version if necessary.
- Use goopdl.
- Default to ARM64 unless the target device specifies otherwise.
- Include split APKs.
- Verify downloaded Base APK and splits.
- Save to the Grapk download directory.
- Present the result.

**Example 2: F-Droid**

User:

> Download Firefox from F-Droid.

Expected behavior:

- Identify F-Droid as source.
- Resolve the package ID.
- Use apkeep with `-d f-droid`.
- Inspect available versions if necessary.
- Download the selected version.
- Calculate SHA-256 hashes.
- Generate a unified manifest.

**Example 3: APKPure**

User:

> Search for VLC and download version 3.6.0 from APKPure.

Expected behavior:

- Explain APKPure's security warning.
- Ask for explicit acknowledgment.
- Resolve and validate the package ID.
- Use apkeep with `-d apk-pure`.
- Include its required danger acknowledgment only after consent.
- Download the requested version if available.
- Calculate local hashes.
- Clearly label the source as APKPure.

**Example 4: Android TV**

User:

> Download com.spotify.music for Android TV.

Expected behavior:

- Detect Google Play as the default source.
- Use goopdl.
- Select `--arch tv`.
- Inspect delivery if needed.
- Download the compatible build.
- Report the TV variant.

**Example 5: Bulk download**

User:

> Download all these applications.

Expected behavior:

- Resolve every app independently.
- Build a download queue.
- Route each application.
- Limit concurrency.
- Continue after individual failures.
- Present a consolidated report.

### Final response format

After a successful download, report:

**Download completed**

- Application:
- Package ID:
- Source:
- Engine:
- Version:
- Version code:
- Architecture:
- Files downloaded:
- Total size:
- Verification status:
- Download location:

For split APK downloads, provide the correct `adb install-multiple` command when available.

Never claim that an app is installable from a base APK alone when split APKs are required.

Do not install applications onto a connected Android device unless explicitly requested.

Adapt the response language to the user. Prefer Indonesian for Indonesian requests.

---

# 16. REPOSITORY STRUCTURE

Build a professional repository inspired by brand-kickstart.

Suggested structure:

grapk/
│
├── README.md
├── LICENSE
├── CONTRIBUTING.md
├── CHANGELOG.md
├── .gitignore
│
├── .github/
│   └── workflows/
│       └── ci.yml
│
├── .claude-plugin/
│   ├── plugin.json
│   └── marketplace.json
│
├── skills/
│   └── grapk/
│       ├── SKILL.md
│       │
│       ├── scripts/
│       │   ├── grapk.py
│       │   └── grapk_lib/
│       │       ├── __init__.py
│       │       ├── cli.py
│       │       ├── router.py
│       │       ├── resolver.py
│       │       ├── download_manager.py
│       │       ├── manifest.py
│       │       ├── verifier.py
│       │       ├── output.py
│       │       ├── process.py
│       │       └── engines/
│       │           ├── __init__.py
│       │           ├── goopdl.py
│       │           └── apkeep.py
│       │
│       └── references/
│           ├── engine-reference.md
│           ├── source-routing.md
│           ├── troubleshooting.md
│           ├── security-and-integrity.md
│           ├── supported-sources.md
│           └── compatibility.md
│
├── tests/
│   ├── test_router.py
│   ├── test_resolver.py
│   ├── test_goopdl_adapter.py
│   ├── test_apkeep_adapter.py
│   ├── test_manifest.py
│   ├── test_verifier.py
│   ├── test_security.py
│   └── fixtures/
│
└── docs/
    ├── architecture.md
    ├── examples.md
    └── demo/

You may improve this structure when justified, but preserve the separation between:

- Skill instructions.
- Engine adapters.
- Download orchestration.
- References and documentation.
- Automated tests.

Do not put downloaded APKs or user credentials in the repository.

Do not put runtime-generated files inside the installed skill directory.

---

# 17. SKILL.MD QUALITY

The `SKILL.md` is the most important user-facing agent instruction.

It must:

- Use valid Agent Skills metadata/frontmatter.
- Have a concise, descriptive activation description.
- Explain the source-routing policy.
- Explain when to execute each operation.
- Reference bundled scripts using paths relative to the skill directory.
- Reference detailed documentation rather than putting every technical detail into the main file.
- Provide executable command examples.
- Include the APKPure security requirement.
- Explain dependency checking.
- Explain how to handle errors.
- Explain how to report download results.
- Avoid overly long and repetitive instructions.

The skill must work when the agent is installed independently of the full source repository.

Do not assume that a user's current working directory is the repository root.

Resolve the skill directory from the script's own location where appropriate.

When invoking Python scripts, use their full path.

---

# 18. INSTALLATION AND COMPATIBILITY

The repository must target:

- Claude Code.
- Codex.
- Cursor.
- Google Antigravity.
- Claude.ai.
- ChatGPT: brainstorm and instruction-generation only.

The full execution experience is intended for agents with terminal and local filesystem access.

Claude.ai capabilities may depend on sandbox restrictions and native binary availability.

ChatGPT should be documented as brainstorm-only for this distribution. Do not falsely claim that it can execute the user's local goopdl or apkeep binaries from an uploaded skill.

Include installation instructions for each supported environment.

Investigate the latest official Agent Skills conventions and each platform's skill directory.

Personal installation paths to consider:

Claude Code:

`~/.claude/skills/grapk/`

Codex:

`~/.codex/skills/grapk/`

Cursor:

`~/.cursor/skills/grapk/`

Google Antigravity:

`~/.gemini/config/skills/grapk/`

Project-level Antigravity:

`.agents/skills/grapk/`

Also provide installation using the skills CLI when supported.

Support Claude Code plugin installation if the appropriate plugin manifest and marketplace format are verified.

Provide a clean distributable skill ZIP for Claude.ai upload where applicable.

Do not claim a platform is fully supported until its installation structure has been verified.

The core skill should remain platform-neutral.

---

# 19. DEPENDENCY INSTALLATION

Grapk should reuse existing binaries rather than reimplement them.

Document the official engine installation methods.

goopdl:

https://villoh.github.io/goopdl/

apkeep:

https://github.com/EFForg/apkeep

Requirements:

- Check whether the engine already exists.
- Check its version.
- Test whether the executable responds to `--help`.
- Provide the official installation command when missing.
- Never automatically install native binaries without user approval.
- Never use unofficial binary mirrors.
- Never silently upgrade an existing engine.
- Document how to update both engines.

The Grapk Python wrapper itself should work with Python's standard library where practical.

Avoid mandatory third-party Python dependencies.

If any external Python package is introduced, explain why it is necessary and keep the dependency lightweight.

---

# 20. DOCUMENTATION AND USER EXPERIENCE

The README must look and feel like a real open-source developer tool.

Write it in polished English.

Include:

1. Project title and short explanation.
2. Logo or simple original SVG identity.
3. Feature overview.
4. Engine architecture.
5. Routing matrix.
6. Installation.
7. Usage examples.
8. Engine requirements.
9. Source limitations.
10. Security and verification notes.
11. Supported AI agents.
12. Troubleshooting.
13. Development and testing.
14. License.

Do not use fake badges, fake test results, fake download statistics, or invented performance benchmarks.

Include a clear visual engine routing diagram.

Use practical examples rather than generic marketing language.

The overall positioning should be:

**Grapk — One AI skill. Multiple APK sources. Intelligent engine routing.**

The branding should be clean, modern, technical, and recognizable.

Create a simple original SVG logo for Grapk if appropriate. Do not use generic AI-generated gradients, excessive decorative elements, or an unrelated Android mascot.

---

# 21. TESTING STRATEGY

Testing must not depend on actually downloading proprietary or copyrighted applications.

Build a deterministic test suite with mocked subprocess calls.

Test at minimum:

### Source routing

- Google Play URL routes to goopdl.
- Google Play package ID routes to goopdl.
- Name-only request defaults to Google Play.
- F-Droid routes to apkeep.
- APKPure routes to apkeep.
- Unsupported source is rejected.
- Explicit source overrides default routing.
- Engine failure does not silently switch to another source.

### Security

- APKPure download without acknowledgment is rejected.
- APKPure download with explicit acknowledgment is permitted.
- No authentication token appears in logs.
- No `shell=True`.
- No uncontrolled file path.
- No accidental Google Play apkeep command.
- No deletion of user files.

### Download handling

- Latest version.
- Exact version.
- Architecture.
- Split APKs.
- Optional extras.
- Custom destination.
- Existing output directory.
- Incomplete download.
- Network interruption.
- Rate limiting.
- Missing binary.
- Invalid package ID.
- Missing metadata.

### Manifest

- Correct JSON structure.
- Multiple APK files.
- File size.
- SHA-256.
- Source digest status.
- Unknown metadata represented honestly.
- No credentials in manifest.

### Cross-platform

Test path handling for:

- macOS/Linux.
- Windows.

Use Python `unittest` or another lightweight test framework.

Live network integration tests must be opt-in and should not run automatically in the normal test suite.

The CI workflow should run deterministic tests only.

---

# 22. SELF-DIAGNOSTICS

Implement:

`python3 scripts/grapk.py doctor`

It should provide a clean report:

Grapk Environment Check

[OK] Python runtime  
[OK] goopdl found  
[OK] goopdl version  
[OK] apkeep found  
[OK] apkeep version  
[OK] Output directory writable  
[WARN] Android inspection tools unavailable  
[INFO] Google Play authentication: anonymous mode

Use actual detected states.

Never print token values.

Include recommended actions for failed checks.

Also implement:

`python3 scripts/grapk.py --version`

and:

`python3 scripts/grapk.py --help`

---

# 23. EXECUTION PLAN

Execute the project in the following phases.

Do not stop after producing an architecture proposal.

## Phase 1 — Research

- Inspect brand-kickstart repository architecture.
- Read all relevant goopdl documentation.
- Read apkeep usage and source-specific documentation.
- Inspect available engine versions and CLI interfaces if installed.
- Verify current Agent Skills specification.
- Create an implementation notes document.

## Phase 2 — Architecture

- Design deterministic routing.
- Define normalized command interfaces.
- Define JSON output schema.
- Define download manifest.
- Define engine-specific error mapping.
- Define directory layout.

## Phase 3 — Implementation

Build:

- Agent skill.
- Source resolver.
- Engine adapters.
- Unified CLI.
- Download manager.
- Manifest generator.
- Integrity checker.
- Diagnostics.

Do not write a fake implementation.

Every advertised function must actually work or be explicitly marked as a limitation.

## Phase 4 — Documentation

Create:

- README.
- SKILL.md.
- Engine reference.
- Source routing documentation.
- Security documentation.
- Troubleshooting.
- Installation guides.

## Phase 5 — Testing

Run the entire deterministic test suite.

Fix failing tests.

Validate JSON output.

Validate SKILL.md metadata.

Verify that the core CLI works with mocked engine executables.

## Phase 6 — Packaging

Prepare:

- Complete repository.
- Claude Code plugin packaging, if verified.
- Portable skill folder.
- Claude.ai distributable ZIP, where applicable.
- Cross-agent installation instructions.

Ensure that the skill folder contains all necessary files.

## Phase 7 — Final report

Summarize:

- Implemented features.
- Routing behavior.
- Supported engines.
- Supported repositories.
- Dependency requirements.
- Test results.
- Known limitations.
- Installation instructions.
- Example commands.

Do not claim tests passed unless they were actually executed.

---

# 24. ACCEPTANCE CRITERIA

The project is not complete until all of the following conditions are satisfied.

[ ] Repository named `grapk` exists.

[ ] Product branding consistently uses `Grapk`.

[ ] Skill ID is `grapk`.

[ ] CLI command is `grapk` or the documented Python entry point.

[ ] Valid SKILL.md exists.

[ ] Google Play defaults to goopdl.

[ ] F-Droid routes to apkeep.

[ ] APKPure routes to apkeep.

[ ] Unsupported repositories are rejected honestly.

[ ] The source router is deterministic.

[ ] goopdl search works through the wrapper.

[ ] Google Play information inspection works.

[ ] Latest version discovery works.

[ ] Version selection works.

[ ] Architecture selection works.

[ ] Split APK support works.

[ ] Optional OBB/asset pack handling works where supported.

[ ] apkeep version listing works where supported.

[ ] Download output directories are organized.

[ ] Download manifest is generated.

[ ] SHA-256 hashes are calculated.

[ ] Google Play integrity verification is used where supported.

[ ] APKPure acknowledgment is enforced.

[ ] Credentials never leak into logs.

[ ] Failure and retry handling is implemented.

[ ] Diagnostic command works.

[ ] Unit tests pass.

[ ] README is complete.

[ ] Cross-agent installation instructions are included.

[ ] No fake capabilities or unsupported source claims.

[ ] No user APKs or credentials are committed to the repository.

[ ] No inconsistent `GrAPK` branding remains in user-facing files.

---

# 25. FINAL ENGINEERING PRINCIPLES

Follow these principles throughout development:

1. **Correctness over feature count.**
2. **Use native engines instead of reimplementing download protocols.**
3. **Never guess a package ID, version, architecture, or download result.**
4. **Never silently change download sources.**
5. **Never treat an unknown source as supported.**
6. **Never misrepresent local checksums as source authenticity verification.**
7. **Never expose authentication information.**
8. **Respect source rate limits.**
9. **Make errors understandable to non-technical users.**
10. **Keep the core skill lightweight and portable.**
11. **Keep detailed technical knowledge inside reference documentation.**
12. **Make the AI orchestrate intelligently while keeping actual command execution deterministic.**
13. **Use the exact brand spelling Grapk consistently.**

Grapk should feel like an intelligent application acquisition system that happens to use goopdl and apkeep behind the scenes.

The user asks for an APK.

Grapk figures out where it comes from, chooses the right engine, retrieves the correct artifacts, validates what it can, and delivers a clean result.

**Build the complete working repository now. Do not return only a proposal, pseudo-code, or a collection of disconnected examples.**