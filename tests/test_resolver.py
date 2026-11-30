"""Unit tests for input & URL resolution."""

from __future__ import annotations

import unittest

import _load  # noqa: F401
from grapk_lib.models import (
    GrapkValidationError,
    SOURCE_APK_COMBO,
    SOURCE_APK_MIRROR,
    SOURCE_APK_PURE,
    SOURCE_APP_STORE,
    SOURCE_APTOIDE,
    SOURCE_F_DROID,
    SOURCE_GOOGLE_PLAY,
    SOURCE_SAMSUNG,
)
from grapk_lib.resolver import resolve_input


class TestResolver(unittest.TestCase):
    def test_google_play_url(self) -> None:
        res = resolve_input("https://play.google.com/store/apps/details?id=com.spotify.music&hl=en")
        self.assertEqual(res.package_id, "com.spotify.music")
        self.assertEqual(res.detected_source, SOURCE_GOOGLE_PLAY)
        self.assertFalse(res.is_query)

    def test_fdroid_url(self) -> None:
        res = resolve_input("https://f-droid.org/en/packages/org.mozilla.fennec_fdroid/")
        self.assertEqual(res.package_id, "org.mozilla.fennec_fdroid")
        self.assertEqual(res.detected_source, SOURCE_F_DROID)

    def test_apkpure_url(self) -> None:
        res = resolve_input("https://apkpure.com/vlc-for-android/org.videolan.vlc")
        self.assertEqual(res.package_id, "org.videolan.vlc")
        self.assertEqual(res.detected_source, SOURCE_APK_PURE)

    def test_samsung_galaxy_store_urls(self) -> None:
        res1 = resolve_input("https://galaxystore.samsung.com/detail/com.sec.android.app.sbrowser")
        self.assertEqual(res1.package_id, "com.sec.android.app.sbrowser")
        self.assertEqual(res1.detected_source, SOURCE_SAMSUNG)

        res2 = resolve_input("https://apps.samsung.com/appquery/appDetail.as?appId=com.samsung.android.app.notes")
        self.assertEqual(res2.package_id, "com.samsung.android.app.notes")
        self.assertEqual(res2.detected_source, SOURCE_SAMSUNG)

    def test_apkcombo_and_apkmirror_urls(self) -> None:
        res_ac = resolve_input("https://apkcombo.com/whatsapp/com.whatsapp/")
        self.assertEqual(res_ac.package_id, "com.whatsapp")
        self.assertEqual(res_ac.detected_source, SOURCE_APK_COMBO)
        self.assertFalse(res_ac.is_query)

        res_am = resolve_input("https://www.apkmirror.com/apk/whatsapp-inc/whatsapp/")
        self.assertIsNone(res_am.package_id)
        self.assertEqual(res_am.detected_source, SOURCE_APK_MIRROR)
        self.assertEqual(res_am.source_url, "https://www.apkmirror.com/apk/whatsapp-inc/whatsapp/")
        self.assertFalse(res_am.is_query)

    def test_aptoide_urls(self) -> None:
        res_app = resolve_input("https://whatsapp.en.aptoide.com/app")
        self.assertIsNone(res_app.package_id)
        self.assertEqual(res_app.detected_source, SOURCE_APTOIDE)
        self.assertFalse(res_app.is_query)

        res_appid = resolve_input("https://whatsapp.en.aptoide.com/?store_name=apkmolds&app_id=77599437")
        self.assertIsNone(res_appid.package_id)
        self.assertEqual(res_appid.detected_source, SOURCE_APTOIDE)
        self.assertFalse(res_appid.is_query)

        res_home = resolve_input("https://en.aptoide.com/")
        self.assertEqual(res_home.detected_source, SOURCE_APTOIDE)
        self.assertTrue(res_home.is_query)

    def test_app_store_urls_and_numeric_id(self) -> None:
        res_url = resolve_input("https://apps.apple.com/us/app/fuelmeter/id6747055781")
        self.assertEqual(res_url.detected_source, SOURCE_APP_STORE)
        self.assertEqual(res_url.app_id, "6747055781")
        self.assertEqual(res_url.country, "US")
        self.assertFalse(res_url.is_query)

        res_num = resolve_input("6747055781")
        self.assertEqual(res_num.app_id, "6747055781")
        self.assertTrue(res_num.is_query)

    def test_unsupported_store_url(self) -> None:
        res = resolve_input("https://en.uptodown.com/android/download/example")
        self.assertIsNone(res.detected_source)
        self.assertEqual(res.unsupported_source_name, "Uptodown")

    def test_pkg_at_version(self) -> None:
        res = resolve_input("org.mozilla.fennec_fdroid@161.0.0")
        self.assertEqual(res.package_id, "org.mozilla.fennec_fdroid")
        self.assertEqual(res.version, "161.0.0")
        self.assertIsNone(res.detected_source)

    def test_conflicting_version_raises(self) -> None:
        with self.assertRaises(GrapkValidationError):
            resolve_input("org.mozilla.fennec_fdroid@161.0.0", explicit_version="160.0.0")

    def test_plain_query(self) -> None:
        res = resolve_input("Spotify")
        self.assertIsNone(res.package_id)
        self.assertEqual(res.query, "Spotify")
        self.assertTrue(res.is_query)

    def test_empty_rejected(self) -> None:
        with self.assertRaises(GrapkValidationError):
            resolve_input("   ")


if __name__ == "__main__":
    unittest.main()
