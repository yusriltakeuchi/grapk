# Troubleshooting

## Run Self-Diagnostics First

```bash
python3 <skill-dir>/scripts/grapk.py doctor
```

## Common Failures & Remediation

### Missing `goopdl` or `apkeep`
- Grapk does not auto-install native binaries.
- Install `goopdl`: see [https://villoh.github.io/goopdl/docs/installation/](https://villoh.github.io/goopdl/docs/installation/) (e.g., `uv tool install goopdl` or `pipx install goopdl`).
- Install `apkeep`: see [https://github.com/EFForg/apkeep](https://github.com/EFForg/apkeep) (e.g., `brew install apkeep` or `cargo install apkeep`).

### `goopdl` Exit Code `3` — Authentication Failed or Token Pool Busy
- **Token pool busy**: Another `goopdl` process holds the token pool lock. Wait for the active download to finish rather than launching parallel retries.
- **Dispenser unavailable / all profiles rejected**: Anonymous auth relies on Aurora Store's public token dispenser. Retry later or check `goopdl auth status`.

### `goopdl` Exit Code `5` — Rate Limited (HTTP 429)
- `goopdl` already retries delivery requests with backoff before exiting `5`.
- Wait before retrying, lower `--concurrency` in bulk downloads, or switch network/country/account.

### `goopdl` Exit Code `4` — Version Unavailable
- Confirm the package ID exists in the target region (`--country` + `--proxy`).
- Run `grapk.py latest <pkg>` to see which version code Google Play is serving.

### `apkeep` Architecture Errors
- `tv` is valid only for `goopdl`, not `apkeep`. Use `arm64`, `armv7`, `x86`, or `x86_64`.

### `--packaging merge` Fails (`APKEditor` missing or unsigned APK)
- `--packaging bundle` creates a single `.apks` file using Python stdlib alone and requires no extra tools.
- For `--packaging merge`, install `APKEditor` on `PATH` or pass `--apkeditor-jar /path/to/APKEditor.jar` with Java 11+.
