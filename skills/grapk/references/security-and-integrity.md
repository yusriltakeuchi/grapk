# Security & Integrity Model

## 1. APKPure Risk Disclosure & Gate

EFF's `apkeep` documentation (`USAGE-apkpure.md`) explicitly warns:
> *"APKPure is a clone of the Google Play Store which has been found modifying apps available on Google Play to distribute malware."*

Grapk enforces:
- Never silently setting `acknowledge_dangers=true`.
- Never falling back to APKPure when Google Play fails.
- Rejecting APKPure downloads unless `--acknowledge-apkpure-risk` is passed after explicit user confirmation.
- Labeling APKPure artifacts honestly in `grapk-manifest.json` (`source_verified: false`).

## 2. F-Droid Verification

- Grapk always uses official `apkeep -d f-droid` behavior and **never** passes `verify-index=false`.
- `apkeep` verifies APK signatures against F-Droid's repository metadata and alerts if verification fails.

## 3. Google Play Anonymous & Account Auth Safety

- `goopdl` defaults to anonymous authentication via Aurora Store's public token dispenser.
- This is **not** an official Google API and depends on external dispenser availability.
- Grapk never stores tokens, prints tokens, reads browser cookies, or runs `goopdl auth logout` / `auth login` automatically.
- All CLI logs, error messages, and `grapk-manifest.json` files pass through `redact_secrets()`.

## 4. Seven-Stage Verification Distinction

Grapk explicitly separates verification levels instead of overclaiming authenticity:

1. **Download completed** — engine exited `0`.
2. **Files exist** — artifacts verified on disk in the target version folder.
3. **Files non-empty** — zero-byte files rejected.
4. **Local SHA-256 computed** — confirms byte integrity *since download*; does **not** by itself prove publisher authenticity.
5. **Source-provided digest verified** — for Google Play (`goopdl --integrity-manifest`), base and split APKs are checked against Google's SHA-256/SHA-1 digests. OBB and Play Asset Delivery extras lack digest metadata and are marked unverified honestly.
6. **Package metadata inspected** — optional `aapt2` / `aapt` check (marked not inspected if absent).
7. **Signing certificate inspected** — optional `apksigner verify --print-certs` fingerprint extraction (trust still requires comparing the fingerprint against a known developer reference).

## 5. Split-APK Packaging Modes & Integrity

- `splits` (default): Original unmodified signed APKs; Google Play digests remain valid.
- `bundle` (`.apks`): Unmodified original APKs placed in a `ZIP_STORED` `.apks` container; original signatures and Google digests remain intact.
- `merge` (`.apk`, opt-in `--acknowledge-merge-resign`): Repackages splits via `APKEditor` and requires re-signing. Original publisher signatures and Google Play digests **do not apply** (`repackaged: true`, `source_verified: false`).
