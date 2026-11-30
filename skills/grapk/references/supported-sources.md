# Supported Sources & Capabilities

| Capability | Google Play (`goopdl`) | F-Droid (`apkeep`) | APKPure (`apkeep`) | Huawei AppGallery (`apkeep`*) | Samsung Galaxy Store (`grapk`) | APKCombo (`grapk`) | APKMirror (`grapk`*) | Aptoide (`grapk`) |
|---|---|---|---|---|---|---|---|---|
| Search by app name | Yes (`goopdl search`) | Yes (`search.f-droid.org`) | No (use package ID / URL) | No (use package ID / URL) | No (use package ID / URL) | Yes (`apkcombo.com/search`) | Yes *(when unblocked)* | Yes (`ws75.aptoide.com`) |
| Rich app metadata (`info`) | Yes (`goopdl info --raw`) | Partial (versions + suggested code; no ratings) | Minimal (versions list only) | Minimal (versions list only) | Partial (name, version, product ID, `contentSize`; no ratings) | Partial (name, version, archs, size, min Android) | Partial (versions list *(when unblocked)*) | Yes (developer/store, rating, downloads, `md5sum`, `malware.rank`) |
| Latest rollout probe (`latest`) | Yes (`goopdl latest`) | Top version from index | Top version from listing | Top version from listing | Current stub version for device/SDK/CSC | Current release | Top version from listing *(when unblocked)* | Current latest via `getMeta` |
| Historical version listing | No (current rollout + exact version code if known) | Yes (`apkeep -l -o output_format=json`) | Yes (`apkeep -l`) | Source-dependent | No (current stub build only) | No (current build on `/download/apk`) | Yes *(when unblocked)* | Yes (`getVersions` -> `getMeta?app_id=`) |
| Split APKs | Yes (`--splits` default) | N/A (universal/ABI APKs) | Source-dependent | Source-dependent | Single APK from stub endpoint | Single APK or `.xapk` bundle | Single APK or `.apkm` bundle | Single APK (warns if OBB present) |
| OBB / Asset packs (`--extras`) | Yes | No | No | No | No | No | No | No (warns if OBB metadata exists) |
| Source digest/signature verification | Yes (Base + Splits via `--integrity-manifest`; OBB/extras unverified) | Yes (F-Droid index verification) | No (untrusted third-party mirror) | No | `contentSize` byte-length check + local `apksigner` / `aapt2` | `Content-Length` check + local `apksigner` / `aapt2` | `Content-Length` check + local `apksigner` / `aapt2` | `filesize` + `md5sum` check + local `apksigner` / `aapt2` |

\* `huawei-app-gallery` is supported only when advertised by the locally installed `apkeep` binary (`apkeep 1.0.0` includes it in `--help`).
\* `samsung-galaxy-store` uses Samsung's `vas.samsungapps.com/stub/stubDownload.as` endpoint via `GrapkAdapter` and primarily serves Samsung / stub-approved packages.
\* `apk-mirror` stops cleanly if `apkmirror.com` presents a Cloudflare anti-bot challenge (`403 Cf-Mitigated: challenge`), without bypassing it.
\* `aptoide` downloads from community/third-party Aptoide stores and verifies `md5sum` + `filesize`; builds whose `malware.rank` is not `TRUSTED` emit a warning.

## Explicitly Unsupported Sources

Grapk rejects requests targeting unsupported repositories (such as Uptodown) rather than scraping unsupported sites or silently switching to another repository.
