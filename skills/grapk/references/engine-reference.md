# Engine Reference

Grapk wraps two native CLI engines via `subprocess.run(..., shell=False)` without reimplementing store protocols.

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
