"""Unit tests for deterministic source routing."""

from __future__ import annotations

import unittest

import _load  # noqa: F401
from grapk_lib.models import (
    ENGINE_APKEEP,
    ENGINE_GOOPDL,
    ENGINE_GRAPK,
    ENGINE_IPATOOL,
    GrapkRoutingError,
    SOURCE_APK_COMBO,
    SOURCE_APK_MIRROR,
    SOURCE_APK_PURE,
    SOURCE_APP_STORE,
    SOURCE_APTOIDE,
    SOURCE_F_DROID,
    SOURCE_GOOGLE_PLAY,
    SOURCE_HUAWEI,
    SOURCE_SAMSUNG,
)
from grapk_lib.resolver import resolve_input
from grapk_lib.router import route_request


class TestRouter(unittest.TestCase):
    def test_google_play_url_routes_to_goopdl(self) -> None:
        res = resolve_input("https://play.google.com/store/apps/details?id=com.spotify.music")
        dec = route_request(res)
        self.assertEqual(dec.source_id, SOURCE_GOOGLE_PLAY)
        self.assertEqual(dec.engine, ENGINE_GOOPDL)

    def test_package_id_defaults_to_google_play(self) -> None:
        res = resolve_input("com.spotify.music")
        dec = route_request(res)
        self.assertEqual(dec.source_id, SOURCE_GOOGLE_PLAY)
        self.assertEqual(dec.engine, ENGINE_GOOPDL)

    def test_name_only_defaults_to_google_play(self) -> None:
        res = resolve_input("Spotify")
        dec = route_request(res)
        self.assertEqual(dec.source_id, SOURCE_GOOGLE_PLAY)
        self.assertEqual(dec.engine, ENGINE_GOOPDL)

    def test_fdroid_routes_to_apkeep(self) -> None:
        res = resolve_input("org.mozilla.fennec_fdroid")
        dec = route_request(res, explicit_source="f-droid")
        self.assertEqual(dec.source_id, SOURCE_F_DROID)
        self.assertEqual(dec.engine, ENGINE_APKEEP)
        self.assertEqual(dec.apkeep_source_arg, "f-droid")

    def test_apkpure_routes_to_apkeep(self) -> None:
        res = resolve_input("https://apkpure.com/app/com.example.app")
        dec = route_request(res)
        self.assertEqual(dec.source_id, SOURCE_APK_PURE)
        self.assertEqual(dec.engine, ENGINE_APKEEP)
        self.assertEqual(dec.apkeep_source_arg, "apk-pure")

    def test_verified_huawei_source_when_advertised_by_apkeep(self) -> None:
        res = resolve_input("com.example.app")
        dec = route_request(
            res,
            explicit_source="huawei-app-gallery",
            supported_apkeep_sources=("apk-pure", "f-droid", "huawei-app-gallery"),
        )
        self.assertEqual(dec.source_id, SOURCE_HUAWEI)
        self.assertEqual(dec.engine, ENGINE_APKEEP)

    def test_unsupported_source_rejected(self) -> None:
        res = resolve_input("com.example.app")
        with self.assertRaises(GrapkRoutingError):
            route_request(res, explicit_source="uptodown")

    def test_unsupported_url_rejected(self) -> None:
        res = resolve_input("https://en.uptodown.com/android/download/example")
        with self.assertRaises(GrapkRoutingError):
            route_request(res)

    def test_explicit_source_overrides_url_or_default(self) -> None:
        res = resolve_input("https://play.google.com/store/apps/details?id=com.example.app")
        dec = route_request(res, explicit_source="fdroid")
        self.assertEqual(dec.source_id, SOURCE_F_DROID)
        self.assertEqual(dec.engine, ENGINE_APKEEP)

    def test_google_play_apkeep_fallback_disabled_by_default(self) -> None:
        res = resolve_input("com.spotify.music")
        dec = route_request(res, allow_apkeep_google_play_fallback=False)
        self.assertEqual(dec.engine, ENGINE_GOOPDL)
        self.assertFalse(dec.fallback_mode)

        dec_fb = route_request(res, allow_apkeep_google_play_fallback=True)
        self.assertEqual(dec_fb.engine, ENGINE_APKEEP)
        self.assertTrue(dec_fb.fallback_mode)

    def test_samsung_routes_to_grapk_adapter(self) -> None:
        res = resolve_input("https://galaxystore.samsung.com/detail/com.sec.android.app.sbrowser")
        dec = route_request(res)
        self.assertEqual(dec.source_id, SOURCE_SAMSUNG)
        self.assertEqual(dec.engine, ENGINE_GRAPK)

        dec_alias = route_request(resolve_input("com.sec.android.app.sbrowser"), explicit_source="samsung")
        self.assertEqual(dec_alias.source_id, SOURCE_SAMSUNG)
        self.assertEqual(dec_alias.engine, ENGINE_GRAPK)

    def test_apkcombo_and_apkmirror_route_to_grapk_adapter(self) -> None:
        dec_ac = route_request(resolve_input("https://apkcombo.com/whatsapp/com.whatsapp/"))
        self.assertEqual(dec_ac.source_id, SOURCE_APK_COMBO)
        self.assertEqual(dec_ac.engine, ENGINE_GRAPK)

        dec_am = route_request(resolve_input("https://www.apkmirror.com/apk/whatsapp-inc/whatsapp/"))
        self.assertEqual(dec_am.source_id, SOURCE_APK_MIRROR)
        self.assertEqual(dec_am.engine, ENGINE_GRAPK)

    def test_aptoide_routes_to_grapk_adapter(self) -> None:
        dec_url = route_request(resolve_input("https://whatsapp.en.aptoide.com/app"))
        self.assertEqual(dec_url.source_id, SOURCE_APTOIDE)
        self.assertEqual(dec_url.engine, ENGINE_GRAPK)

        dec_explicit = route_request(resolve_input("org.fdroid.fdroid"), explicit_source="aptoide")
        self.assertEqual(dec_explicit.source_id, SOURCE_APTOIDE)
        self.assertEqual(dec_explicit.engine, ENGINE_GRAPK)

    def test_app_store_routes_to_ipatool(self) -> None:
        dec_url = route_request(resolve_input("https://apps.apple.com/us/app/fuelmeter/id6747055781"))
        self.assertEqual(dec_url.source_id, SOURCE_APP_STORE)
        self.assertEqual(dec_url.engine, ENGINE_IPATOOL)

        dec_explicit = route_request(resolve_input("com.yurani.fuelmeter"), explicit_source="ios")
        self.assertEqual(dec_explicit.source_id, SOURCE_APP_STORE)
        self.assertEqual(dec_explicit.engine, ENGINE_IPATOOL)


if __name__ == "__main__":
    unittest.main()
