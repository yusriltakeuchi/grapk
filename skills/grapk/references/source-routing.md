# Deterministic Source Routing

Grapk never lets an LLM guess or arbitrarily pick a download backend. Routing is enforced deterministically in `scripts/grapk_lib/router.py` and `scripts/grapk_lib/resolver.py`.

## Resolution Priority

1. **Explicit `--source` flag** (`google-play`, `f-droid`, `apk-pure`, `samsung-galaxy-store`, `apk-combo`, `apk-mirror`, `aptoide`, `app-store`, verified `apkeep` source ID, or registered `GrapkAdapter` source).
2. **Marketplace URL**:
   - `play.google.com` / `market.android.com` -> `google-play` (`goopdl`)
   - `f-droid.org` -> `f-droid` (`apkeep -d f-droid`)
   - `apkpure.com` -> `apk-pure` (`apkeep -d apk-pure`)
   - `appgallery.huawei.com` -> `huawei-app-gallery` (`apkeep -d huawei-app-gallery` if supported by local `apkeep`)
   - `galaxystore.samsung.com` / `apps.samsung.com` -> `samsung-galaxy-store` (`GrapkAdapter`)
   - `apkcombo.com` / `apkcombo.app` -> `apk-combo` (`GrapkAdapter`)
   - `apkmirror.com` / `www.apkmirror.com` -> `apk-mirror` (`GrapkAdapter`)
   - `aptoide.com` / `*.aptoide.com` -> `aptoide` (`GrapkAdapter`)
   - `apps.apple.com` / `itunes.apple.com` -> `app-store` (`ipatool`)
   - Known unsupported URLs (`uptodown.com`) -> explicit `GrapkRoutingError`
3. **Explicit request configuration** (when provided programmatically).
4. **Default**: Package ID alone (`com.spotify.music`) or app name (`Spotify`) -> `google-play` (`goopdl`).

## Routing Matrix

| Requested Source | Canonical ID | Engine | Mandatory Guards |
|---|---|---|---|
| Google Play / Play Store / default | `google-play` | `goopdl` | Never silently routed to `apkeep` |
| F-Droid | `f-droid` | `apkeep` | Always passes `-d f-droid`; keeps signature verification |
| APKPure | `apk-pure` | `apkeep` | Always passes `-d apk-pure`; download requires `--acknowledge-apkpure-risk` |
| Samsung Galaxy Store / `samsung` | `samsung-galaxy-store` | `grapk` | Built-in `GrapkAdapter` stub endpoint; validates `contentSize` |
| APKCombo / `apkcombo` | `apk-combo` | `grapk` | Built-in `GrapkAdapter` (`apkcombo.com`); validates `Content-Length` |
| APKMirror / `apkmirror` | `apk-mirror` | `grapk` | Built-in `GrapkAdapter`; stops cleanly if Cloudflare challenge (`403`) is returned |
| Aptoide / `aptoide` | `aptoide` | `grapk` | Built-in `GrapkAdapter` (`ws75.aptoide.com`); validates `filesize` + `md5sum` and warns on non-`TRUSTED` `malware.rank` |
| Apple App Store / `app-store` / `ios` / `ipa` | `app-store` | `ipatool` | Uses native `ipatool`; requires Apple ID login (`grapk.py auth login` or Keychain session) + optional 2FA code |
| Other `apkeep` source | Verified ID | `apkeep` | Must appear in `apkeep --help` `[possible values: ...]` |
| Other custom `GrapkAdapter` source | Provider ID | `grapk` | Registered in `GrapkAdapter` (`engines/grapk.py`) |
| Unknown / unsupported | None | None | Rejected honestly without fallback |

## No Silent Fallback Policy

- If `goopdl` fails (rate limit, region lock, unavailable version, or auth error), Grapk **never** falls back to APKPure or F-Droid.
- Using `apkeep -d google-play` is disabled by default and requires explicit `--allow-apkeep-google-play-fallback` plus user-configured credentials (`apkeep.ini` / tokens).
