# Supported Sources & Capabilities

| Capability | Google Play (`goopdl`) | F-Droid (`apkeep`) | APKPure (`apkeep`) | Huawei AppGallery (`apkeep`*) |
|---|---|---|---|---|
| Search by app name | Yes (`goopdl search`) | Yes (`search.f-droid.org`) | No (use package ID / URL) | No (use package ID / URL) |
| Rich app metadata (`info`) | Yes (`goopdl info --raw`) | Partial (versions + suggested code; no ratings) | Minimal (versions list only) | Minimal (versions list only) |
| Latest rollout probe (`latest`) | Yes (`goopdl latest`) | Top version from index | Top version from listing | Top version from listing |
| Historical version listing | No (current rollout + exact version code if known) | Yes (`apkeep -l -o output_format=json`) | Yes (`apkeep -l`) | Source-dependent |
| Split APKs | Yes (`--splits` default) | N/A (universal/ABI APKs) | Source-dependent | Source-dependent |
| OBB / Asset packs (`--extras`) | Yes | No | No | No |
| Source digest/signature verification | Yes (Base + Splits via `--integrity-manifest`; OBB/extras unverified) | Yes (F-Droid index verification) | No (untrusted third-party mirror) | No |

\* `huawei-app-gallery` is supported only when advertised by the locally installed `apkeep` binary (`apkeep 1.0.0` includes it in `--help`).

## Explicitly Unsupported Sources

Grapk rejects requests targeting unsupported repositories (such as APKMirror, Uptodown, Aptoide, APKCombo, or Samsung Galaxy Store) rather than scraping websites or silently switching to another repository.
