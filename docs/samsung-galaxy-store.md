# Samsung Galaxy Store Support (`samsung-galaxy-store`)

Grapk supports **Samsung Galaxy Store** through the built-in extensible [`GrapkAdapter`](../skills/grapk/scripts/grapk_lib/engines/grapk.py) (`engine: "grapk"`), using Samsung's official stub distribution endpoint (`https://vas.samsungapps.com/stub/stubDownload.as`) with pure Python standard-library HTTPS + XML parsing.

> [!NOTE]
> Samsung's `stubDownload.as` endpoint serves **Samsung first-party apps and stub-approved packages**. General third-party apps (such as `com.spotify.music` or `com.whatsapp`) return `resultCode=0: Application is not approved as stub` and should be downloaded from Google Play (`goopdl`) or F-Droid (`apkeep`).

---

## Quick Usage

```bash
# Inspect app metadata & check whether a package supports stub download
python3 skills/grapk/scripts/grapk.py info com.sec.android.app.sbrowser --source samsung --json

# Using a Galaxy Store URL directly
python3 skills/grapk/scripts/grapk.py download https://galaxystore.samsung.com/detail/com.samsung.android.app.notes --json

# Override device profile, Android SDK level, or CSC region code
python3 skills/grapk/scripts/grapk.py download com.samsung.android.goodlock --source "samsung galaxy store" --device-model SM-S928B --sdk 34 --csc XID --json
```

### Accepted Aliases & URLs
- **Canonical `--source` ID:** `samsung-galaxy-store`
- **Aliases:** `samsung`, `samsung-store`, `galaxy-store`, `galaxystore`, `samsung galaxy store`
- **Auto-detected URLs:**
  - `https://galaxystore.samsung.com/detail/<package_id>`
  - `https://apps.samsung.com/appquery/appDetail.as?appId=<package_id>`

### Optional Device Profile Flags
| Flag | Env Override | Default | Description |
|---|---|---|---|
| `--device-model` | `GRAPK_SAMSUNG_MODEL` | `SM-S928B` | Target Samsung device model |
| `--sdk` | `GRAPK_SAMSUNG_SDK` | `34` | Android SDK API level (`19`–`45`) |
| `--csc` | `GRAPK_SAMSUNG_CSC` | `DBT` | Samsung CSC region code (`DBT`, `XID`, `XAA`, etc.) |
| `--country` | — | — | Maps common 2-letter ISO country codes to CSC (e.g. `ID` → `XID`, `US` → `XAA`) when `--csc` is omitted |
| `--arch` | — | `arm64` | Maps `arm64`/`x86_64` → `abiType=64`, `armv7`/`x86` → `abiType=32` (`tv` is unsupported) |

---

## Live-Verified Supported Applications

Because Samsung does not publish a public catalog of stub-enabled packages, the table below lists **38 Samsung ecosystem applications** verified live against `stubDownload.as` (`SM-S928B`, SDK `34`, CSC `DBT`):

### Good Lock & Customization
| Application | Package ID | Verified Version | Approx. Size |
|---|---|---|---|
| Good Lock | `com.samsung.android.goodlock` | `3.0.16.6` | 15.0 MB |
| Sound Assistant | `com.samsung.android.soundassistant` | `6.1.00.9` | 25.6 MB |
| Keys Cafe | `com.samsung.android.keyscafe` | `1.7.00.13` | 76.1 MB |
| QuickStar | `com.samsung.android.qstuner` | `8.1.02.24` | 16.7 MB |
| Edge lighting+ | `com.samsung.android.edgelightingplus` | `9.0.00.4` | 10.7 MB |
| NavStar | `com.samsung.systemui.navillera` | `6.1.05.45` | 14.4 MB |
| One Hand Operation + | `com.samsung.android.sidegesturepad` | `9.4.23.0` | 7.7 MB |
| Home Up | `com.samsung.android.app.homestar` | `15.0.01.19` | 16.0 MB |
| ClockFace | `com.samsung.android.app.clockface` | `3.1.07.0` | 153.9 MB |
| Galaxy Themes | `com.samsung.android.themestore` | `6.0.15.5` | 29.0 MB |

### Core & System Samsung Apps
| Application | Package ID | Verified Version | Approx. Size |
|---|---|---|---|
| Galaxy Store | `com.sec.android.app.samsungapps` | `4.6.12.11` | 67.3 MB |
| Samsung Browser | `com.sec.android.app.sbrowser` | `31.0.0.81` | 318.1 MB |
| Samsung One UI Home | `com.sec.android.app.launcher` | `15.1.01.3` | 15.7 MB |
| Samsung My Files | `com.sec.android.app.myfiles` | `15.2.04.2` | 19.1 MB |
| Samsung Gallery | `com.sec.android.gallery3d` | `15.5.08.0` | 42.5 MB |
| Samsung Messages | `com.samsung.android.messaging` | `15.5.31.9` | 45.6 MB |
| Samsung Email | `com.samsung.android.email.provider` | `6.2.16.5` | 76.5 MB |
| Samsung Calendar | `com.samsung.android.calendar` | `12.5.06.5` | 47.5 MB |
| Reminder | `com.samsung.android.app.reminder` | `12.5.06.1` | 27.3 MB |
| Calculator | `com.sec.android.app.popupcalculator` | `12.3.05.8` | 4.1 MB |
| Clock | `com.sec.android.app.clockpackage` | `12.3.30.38` | 31.5 MB |
| Voice Recorder | `com.sec.android.app.voicenote` | `21.5.45.04` | 30.9 MB |
| Samsung capture | `com.samsung.android.app.smartcapture` | `5.8.59.2` | 55.3 MB |

### Productivity, Camera, Ecosystem & Services
| Application | Package ID | Verified Version | Approx. Size |
|---|---|---|---|
| Samsung Notes | `com.samsung.android.app.notes` | `4.4.46.23` | 198.6 MB |
| Expert RAW | `com.samsung.android.app.galaxyraw` | `3.0.08.10` | 246.1 MB |
| Interpreter | `com.samsung.android.app.interpreter` | `1.1.14.0` | 21.9 MB |
| Bixby | `com.samsung.android.bixby.agent` | `3.7.44.0` | 82.1 MB |
| SmartThings | `com.samsung.android.oneconnect` | `1.8.54.23` | 226.9 MB |
| Galaxy Wearable | `com.samsung.android.app.watchmanager` | `2.2.72.26092361` | 14.5 MB |
| Samsung Health | `com.sec.android.app.shealth` | `7.1.4.003` | 333.2 MB |
| Samsung Wallet | `com.samsung.android.spay` | `6.8.67` | 338.4 MB |
| Samsung Pass | `com.samsung.android.samsungpass` | `5.2.12.7` | 53.4 MB |
| Samsung Cloud | `com.samsung.android.scloud` | `5.7.09.5` | 40.9 MB |
| Samsung Smart Switch Mobile | `com.sec.android.easyMover` | `3.7.74.7` | 39.3 MB |
| Samsung Members | `com.samsung.android.voc` | `5.8.21.3` | 35.1 MB |
| Gaming Hub | `com.samsung.android.game.gamehome` | `8.0.05.8` | 24.7 MB |
| Samsung News | `com.samsung.android.app.spage` | `7.6.05.3` | 34.4 MB |
| Samsung Kids Installer | `com.samsung.android.kidsinstaller` | `10.8.01.2` | 6.5 MB |

---

## Known Rejections & Limitations

During the same live check (`SM-S928B`, SDK `34`, CSC `DBT`), the following returned `resultCode=0`:
- **Not approved / not allowed for stub download:** `com.samsung.android.app.routines`, `com.samsung.android.app.contacts`, `com.samsung.android.app.tips`, `com.samsung.android.app.sharelive`, `com.samsung.android.app.dressroom`, `com.samsung.android.app.taskchanger`, `com.samsung.android.galaxyfinder`, `com.samsung.android.app.galaxyenhancex`, `com.samsung.android.secsoundpicker`, and third-party apps (`com.spotify.music`, `com.whatsapp`).
- **Device/region-conditional:** `com.samsung.android.game.gametools`, `com.samsung.android.tvplus` (*"Couldn't find your app which matches requested conditions"*). Try overriding `--device-model`, `--sdk`, or `--csc` if an app targets a different Galaxy model or carrier region.

To check whether any other package ID works before downloading:
```bash
python3 skills/grapk/scripts/grapk.py info <package_id> --source samsung --json
```
