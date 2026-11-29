# Grapk Usage Examples

## 1. Google Play (Default Source + Split APKs)

```bash
python3 skills/grapk/scripts/grapk.py search "WhatsApp" --json
python3 skills/grapk/scripts/grapk.py info com.whatsapp --json
python3 skills/grapk/scripts/grapk.py latest com.whatsapp --json
python3 skills/grapk/scripts/grapk.py download com.whatsapp --json
```

Output directory:
`~/Downloads/Grapk/google-play/com.whatsapp/<version_code>/`

## 2. Selectable Split Packaging Modes

```bash
# Default: unmodified original split APKs + adb install-multiple command
python3 skills/grapk/scripts/grapk.py download org.localsend.localsend_app --packaging splits

# Option A: single .apks ZIP bundle preserving unmodified APKs & Google Play digests
python3 skills/grapk/scripts/grapk.py download org.localsend.localsend_app --packaging bundle

# Option B: opt-in merged universal .apk via APKEditor (repackaged & requires signing)
python3 skills/grapk/scripts/grapk.py download org.localsend.localsend_app --packaging merge --acknowledge-merge-resign
```

## 3. F-Droid

```bash
python3 skills/grapk/scripts/grapk.py search "Firefox" --source f-droid
python3 skills/grapk/scripts/grapk.py versions org.mozilla.fennec_fdroid --source f-droid
python3 skills/grapk/scripts/grapk.py download org.mozilla.fennec_fdroid --source f-droid --version 161.0.0
```

## 4. APKPure (Explicit Security Confirmation Required)

```bash
# Listing versions works without risk acknowledgment
python3 skills/grapk/scripts/grapk.py versions org.videolan.vlc --source apk-pure

# Downloading requires explicit acknowledgment after warning the user
python3 skills/grapk/scripts/grapk.py download org.videolan.vlc@3.6.0 --source apk-pure --acknowledge-apkpure-risk
```

## 5. Android TV & Bulk Queue

```bash
python3 skills/grapk/scripts/grapk.py download com.spotify.music --arch tv
python3 skills/grapk/scripts/grapk.py bulk com.whatsapp https://f-droid.org/packages/org.mozilla.fennec_fdroid/ --concurrency 2 --json
```
