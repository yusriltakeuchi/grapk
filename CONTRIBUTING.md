# Contributing to Grapk

Thank you for contributing to **Grapk**!

## Branding Rules

Always use the exact capitalization:
- Always use **Grapk** for product references, headings, README content, and user-facing text.
- Always use `grapk` for commands, repository names, package names, directory names, and skill IDs.
- Never use alternative capitalizations, all-uppercase acronyms, or camel-case variations of the name.

## Architecture Principles

1. **Zero external runtime dependencies**: `skills/grapk/scripts/grapk.py` and `grapk_lib/` must use only the Python 3.9+ standard library so the skill works portably across any agent environment.
2. **Deterministic routing**: Never let the AI or heuristics silently switch download sources when an engine fails.
3. **Process safety**: Always execute external binaries via `subprocess.run(argv, shell=False, ...)` with validated inputs and sanitized paths.
4. **Honesty in verification & metadata**: Never fabricate version numbers, metadata fields, or authenticity claims. Local SHA-256 proves file integrity since download, not upstream publisher trust.
5. **Credential safety**: Never log, print, store, or serialize tokens, OAuth cookies, AAS tokens, or private URLs.

## Running Tests

Run the deterministic test suite (requires Python 3.9+, no network calls):

```bash
python3 -m unittest discover -s tests -v
```

Do not commit downloaded APK/OBB files or user credentials to the repository.
