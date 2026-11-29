# Deterministic Source Routing

Grapk never lets an LLM guess or arbitrarily pick a download backend. Routing is enforced deterministically in `scripts/grapk_lib/router.py` and `scripts/grapk_lib/resolver.py`.

## Resolution Priority

1. **Explicit `--source` flag** (`google-play`, `f-droid`, `apk-pure`, or verified `apkeep` source ID).
2. **Marketplace URL**:
   - `play.google.com` / `market.android.com` -> `google-play` (`goopdl`)
   - `f-droid.org` -> `f-droid` (`apkeep -d f-droid`)
   - `apkpure.com` -> `apk-pure` (`apkeep -d apk-pure`)
   - `appgallery.huawei.com` -> `huawei-app-gallery` (`apkeep -d huawei-app-gallery` if supported by local `apkeep`)
   - Known unsupported URLs (`apkmirror.com`, `uptodown.com`, `aptoide.com`, `apkcombo.com`, `galaxystore.samsung.com`) -> explicit `GrapkRoutingError`
3. **Explicit request configuration** (when provided programmatically).
4. **Default**: Package ID alone (`com.spotify.music`) or app name (`Spotify`) -> `google-play` (`goopdl`).

## Routing Matrix

| Requested Source | Canonical ID | Engine | Mandatory Guards |
|---|---|---|---|
| Google Play / Play Store / default | `google-play` | `goopdl` | Never silently routed to `apkeep` |
| F-Droid | `f-droid` | `apkeep` | Always passes `-d f-droid`; keeps signature verification |
| APKPure | `apk-pure` | `apkeep` | Always passes `-d apk-pure`; download requires `--acknowledge-apkpure-risk` |
| Other `apkeep` source | Verified ID | `apkeep` | Must appear in `apkeep --help` `[possible values: ...]` |
| Unknown / unsupported | None | None | Rejected honestly without fallback |

## No Silent Fallback Policy

- If `goopdl` fails (rate limit, region lock, unavailable version, or auth error), Grapk **never** falls back to APKPure or F-Droid.
- Using `apkeep -d google-play` is disabled by default and requires explicit `--allow-apkeep-google-play-fallback` plus user-configured credentials (`apkeep.ini` / tokens).
