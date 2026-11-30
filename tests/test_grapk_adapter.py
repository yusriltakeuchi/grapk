"""Unit tests for the extensible GrapkAdapter and SamsungGalaxyStoreProvider."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

import _load  # noqa: F401
from grapk_lib.download_manager import DownloadManager
from grapk_lib.engines.apkeep import ApkeepAdapter
from grapk_lib.engines.goopdl import GoopdlAdapter
from grapk_lib.engines.grapk import (
    APKComboProvider,
    APKMirrorProvider,
    AptoideProvider,
    GrapkAdapter,
    GrapkSourceProvider,
    SamsungGalaxyStoreProvider,
    WebResponse,
)
from grapk_lib.models import (
    ENGINE_GRAPK,
    GrapkExecutionError,
    GrapkIntegrityError,
    GrapkNotFoundError,
    GrapkValidationError,
    ProcessOutput,
    SOURCE_APK_COMBO,
    SOURCE_APK_MIRROR,
    SOURCE_APTOIDE,
    SOURCE_SAMSUNG,
)
from grapk_lib.resolver import resolve_input
from grapk_lib.router import route_request


_SAMSUNG_OK_XML = """<?xml version="1.0" encoding="utf-8"?>
<result>
  <appId>com.sec.android.app.sbrowser</appId>
  <resultCode>1</resultCode>
  <resultMsg>Download URI Available</resultMsg>
  <downloadURI><![CDATA[https://aka-dn.gw.samsungapps.com/astore_bin/atom/test.apk]]></downloadURI>
  <contentSize>18</contentSize>
  <versionCode>1310081502</versionCode>
  <versionName>31.0.0.81</versionName>
  <productId>000005046627</productId>
  <productName><![CDATA[Samsung Browser]]></productName>
</result>
"""

_SAMSUNG_NOT_STUB_XML = """<?xml version="1.0" encoding="utf-8"?>
<result>
  <appId>com.whatsapp</appId>
  <resultCode>0</resultCode>
  <resultMsg>Application is not approved as stub</resultMsg>
  <downloadURI><![CDATA[]]></downloadURI>
  <contentSize>0</contentSize>
</result>
"""


class _DummyCustomProvider(GrapkSourceProvider):
    source_id = "my-custom-repo"
    display_name = "My Custom Repo"
    aliases = ("my-custom-repo", "myrepo")
    url_hosts = ("repo.example.org",)
    supports_search = True

    def search(self, query: str, *, limit: int = 10, **kwargs: Any) -> Dict[str, Any]:
        return {
            "supported": True,
            "source": self.source_id,
            "results": [{"rank": 1, "title": "Custom App", "package_id": "org.example.custom"}],
        }

    def info(self, package_id: str, **kwargs: Any) -> Dict[str, Any]:
        return {"package_id": package_id, "name": "Custom App", "version_name": "2.0.0", "version_code": "20"}

    def list_versions(self, package_id: str, **kwargs: Any) -> List[Dict[str, Any]]:
        return [{"version_name": "2.0.0", "version_code": "20"}]

    def download(self, package_id: str, *, output_dir: Path, **kwargs: Any) -> Dict[str, Any]:
        output_dir.mkdir(parents=True, exist_ok=True)
        out = output_dir / f"{package_id}-20.apk"
        out.write_bytes(b"custom-apk-payload")
        return {"application_name": "Custom App", "version_name": "2.0.0", "version_code": "20"}


class TestGrapkAdapter(unittest.TestCase):
    def test_register_custom_provider_flows_through_resolver_and_router(self) -> None:
        adapter = GrapkAdapter()
        adapter.register_provider(_DummyCustomProvider())

        self.assertIn(SOURCE_SAMSUNG, adapter.supported_sources())
        self.assertIn("my-custom-repo", adapter.supported_sources())

        resolved = resolve_input("https://repo.example.org/apps/org.example.custom", grapk_engine=adapter)
        self.assertEqual(resolved.detected_source, "my-custom-repo")
        self.assertEqual(resolved.package_id, "org.example.custom")

        decision = route_request(resolved, grapk_engine=adapter)
        self.assertEqual(decision.engine, ENGINE_GRAPK)
        self.assertEqual(decision.source_id, "my-custom-repo")

        by_alias = route_request(resolve_input("org.example.custom"), explicit_source="myrepo", grapk_engine=adapter)
        self.assertEqual(by_alias.engine, ENGINE_GRAPK)
        self.assertEqual(by_alias.source_id, "my-custom-repo")

    def test_samsung_info_and_download_verify_content_size(self) -> None:
        seen_urls: list[str] = []

        def fake_fetch(url: str, timeout: int = 20) -> str:
            seen_urls.append(url)
            return _SAMSUNG_OK_XML

        def fake_dl(url: str, dest: Path, timeout: int = 300) -> Path:
            dest.write_bytes(b"0123456789ABCDEFGH")  # 18 bytes matching contentSize
            return dest

        provider = SamsungGalaxyStoreProvider(text_fetcher=fake_fetch, file_downloader=fake_dl)
        adapter = GrapkAdapter(providers=[provider])

        info = adapter.info("com.sec.android.app.sbrowser", source=SOURCE_SAMSUNG, country="ID", arch="arm64")
        self.assertEqual(info["name"], "Samsung Browser")
        self.assertEqual(info["version_code"], "1310081502")
        self.assertIn("csc=XID", seen_urls[0])
        self.assertIn("abiType=64", seen_urls[0])

        def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
            if "apkeep" in argv[0]:
                return ProcessOutput(argv, 0, "[possible values: apk-pure, f-droid]", "")
            return ProcessOutput(argv, 1, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            dm = DownloadManager(
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=ApkeepAdapter(binary="/usr/bin/apkeep", runner=fake_runner),
                grapk_engine=adapter,
                runner=fake_runner,
            )
            res = dm.download_single(
                "https://galaxystore.samsung.com/detail/com.sec.android.app.sbrowser",
                output_root=tmp,
                arch="armv7",
                device_model="SM-A546B",
                sdk="33",
                csc="DBT",
            )
            self.assertTrue(res.success)
            self.assertEqual(res.engine, ENGINE_GRAPK)
            self.assertEqual(res.source_id, SOURCE_SAMSUNG)
            self.assertEqual(res.version_name, "31.0.0.81")
            self.assertEqual(res.version_code, "1310081502")
            self.assertEqual(len(res.artifacts), 1)
            self.assertTrue(res.artifacts[0].name.endswith("1310081502.apk"))
            self.assertIn("abiType=32", seen_urls[-1])
            self.assertIn("deviceId=SM-A546B", seen_urls[-1])
            self.assertIn("sdkVer=33", seen_urls[-1])

    def test_samsung_size_mismatch_raises_integrity_error(self) -> None:
        provider = SamsungGalaxyStoreProvider(
            text_fetcher=lambda u, t=20: _SAMSUNG_OK_XML,
            file_downloader=lambda u, d, t=300: d.write_bytes(b"too-short") and d or d,
        )
        adapter = GrapkAdapter(providers=[provider])
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(GrapkIntegrityError):
                adapter.download("com.sec.android.app.sbrowser", source=SOURCE_SAMSUNG, output_dir=Path(tmp))

    def test_samsung_non_stub_maps_to_not_found(self) -> None:
        provider = SamsungGalaxyStoreProvider(text_fetcher=lambda u, t=20: _SAMSUNG_NOT_STUB_XML)
        adapter = GrapkAdapter(providers=[provider])
        with self.assertRaises(GrapkNotFoundError):
            adapter.info("com.whatsapp", source=SOURCE_SAMSUNG)

    def test_samsung_rejects_tv_arch(self) -> None:
        provider = SamsungGalaxyStoreProvider(text_fetcher=lambda u, t=20: _SAMSUNG_OK_XML)
        adapter = GrapkAdapter(providers=[provider])
        with self.assertRaises(GrapkValidationError):
            adapter.info("com.sec.android.app.sbrowser", source=SOURCE_SAMSUNG, arch="tv")

    def test_apkcombo_search_info_and_download(self) -> None:
        search_html = (
            '<div class="ak-ad"><a class="akx-row__t" href="https://apkcombo.com/ad/com.fake.ad/">'
            '<span class="akx-row__n">Ad</span></a></div>'
            '<section class="akx-results" aria-label="Apps">'
            '<div class="akx-row">'
            '<a class="akx-row__t" href="https://apkcombo.com/calculator/com.google.android.calculator/">'
            '<span class="akx-row__n"><mark>Calculator</mark></span>'
            '<span class="akx-row__m">Google LLC · Tools</span>'
            "</a></div></section>"
        )
        dl_page_html = (
            '<p class="ak-dlpanel__arch" dir="ltr">arm64-v8a, armeabi-v7a, x86_64, x86</p>'
            '<form id="nu-download-request" method="post">'
            '<input type="hidden" name="soqplay_download_file" value="tok123">'
            '<span id="ak-dlrow-name">Calculator <bdi dir="ltr">8.6</bdi></span>'
            '<span class="ak-badge">APK</span>'
            '<div class="ak-dlrow__m"><bdi dir="ltr">4.5 MB</bdi><bdi dir="ltr">Android 8.0+</bdi></div>'
            "</form>"
        )

        class FakeWeb:
            def request(self, url: str, *, method: str = "GET", **kwargs: Any) -> WebResponse:
                if "/search/" in url:
                    return WebResponse(200, url, {}, search_html)
                if "/app/" in url:
                    return WebResponse(200, "https://apkcombo.com/calculator/com.google.android.calculator/", {}, "")
                if method == "POST":
                    return WebResponse(
                        303,
                        "https://dl.dlapk.net/file/calc123",
                        {"location": "https://dl.dlapk.net/file/calc123"},
                        "",
                    )
                return WebResponse(200, url, {}, dl_page_html)

            def download_file(self, url: str, dest: Path, **kwargs: Any) -> tuple[Path, dict[str, str]]:
                payload = b"fake-apkcombo-apk"
                dest.write_bytes(payload)
                return dest, {
                    "content-length": str(len(payload)),
                    "content-disposition": 'attachment; filename="Calculator-8.6.apk"',
                }

        provider = APKComboProvider(web_client=FakeWeb())  # type: ignore[arg-type]
        adapter = GrapkAdapter(providers=[provider])

        search_res = adapter.search("Calculator", source=SOURCE_APK_COMBO)
        self.assertTrue(search_res["supported"])
        self.assertEqual(len(search_res["results"]), 1)
        self.assertEqual(search_res["results"][0]["package_id"], "com.google.android.calculator")

        def fake_runner(argv: list[str], **kwargs: object) -> ProcessOutput:
            if "apkeep" in argv[0]:
                return ProcessOutput(argv, 0, "[possible values: apk-pure, f-droid]", "")
            return ProcessOutput(argv, 1, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            dm = DownloadManager(
                goopdl=GoopdlAdapter(binary="/usr/bin/goopdl", runner=fake_runner),
                apkeep=ApkeepAdapter(binary="/usr/bin/apkeep", runner=fake_runner),
                grapk_engine=adapter,
                runner=fake_runner,
            )
            res = dm.download_single("com.google.android.calculator", explicit_source="apk-combo", output_root=tmp)
            self.assertTrue(res.success)
            self.assertEqual(res.engine, ENGINE_GRAPK)
            self.assertEqual(res.source_id, SOURCE_APK_COMBO)
            self.assertEqual(res.version_name, "8.6")
            self.assertEqual(res.artifacts[0].name, "Calculator-8.6.apk")

    def test_apkmirror_download_pipeline_and_cloudflare_block(self) -> None:
        repo_html = (
            '<a name="all_versions"></a>'
            '<a class="fontBlack" href="/apk/google-inc/clock/clock-7-10-release/">Clock 7.10</a>'
        )
        variants_html = (
            '<div class="variants-table">'
            '<div class="table-row"><div class="table-cell">Variant</div></div>'
            '<div class="table-row">'
            '<div class="table-cell"><a href="/apk/google-inc/clock/clock-7-10-release/clock-7-10-android-apk-download/">7.10</a><span>APK</span></div>'
            '<div class="table-cell">arm64-v8a</div>'
            '<div class="table-cell">Android 9.0+</div>'
            '<div class="table-cell">nodpi</div>'
            "</div></div>"
        )
        btn_html = '<a class="downloadButton" href="/apk/google-inc/clock/clock-7-10-release/clock-7-10-android-apk-download/download/">Download</a>'
        final_html = '<div class="card-with-tabs"><a href="/wp-content/themes/APKMirror/download.php?id=999">here</a></div>'

        class FakeMirrorWeb:
            def request(self, url: str, **kwargs: Any) -> WebResponse:
                if url.endswith("/download/"):
                    return WebResponse(200, url, {}, final_html)
                if "android-apk-download/" in url:
                    return WebResponse(200, url, {}, btn_html)
                if "-release/" in url:
                    return WebResponse(200, url, {}, variants_html)
                return WebResponse(200, url, {}, repo_html)

            def download_file(self, url: str, dest: Path, **kwargs: Any) -> tuple[Path, dict[str, str]]:
                payload = b"fake-apkmirror-apk"
                dest.write_bytes(payload)
                return dest, {
                    "content-length": str(len(payload)),
                    "content-disposition": 'attachment; filename="Clock-7.10.apk"',
                }

        provider = APKMirrorProvider(web_client=FakeMirrorWeb())  # type: ignore[arg-type]
        adapter = GrapkAdapter(providers=[provider])

        with tempfile.TemporaryDirectory() as tmp:
            res = adapter.download(
                "https://www.apkmirror.com/apk/google-inc/clock/",
                source=SOURCE_APK_MIRROR,
                output_dir=Path(tmp),
                arch="arm64",
            )
            self.assertTrue(Path(res["apk_path"]).is_file())
            self.assertEqual(Path(res["apk_path"]).name, "Clock-7.10.apk")

        # Verify Cloudflare challenge triggers honest GrapkExecutionError without bypass
        from grapk_lib.engines.grapk import _raise_if_cloudflare_blocked

        with self.assertRaises(GrapkExecutionError) as ctx:
            _raise_if_cloudflare_blocked(
                "APKMirror",
                "https://www.apkmirror.com/apk/whatsapp-inc/whatsapp/",
                403,
                {"server": "cloudflare", "cf-mitigated": "challenge"},
                "<title>Just a moment...</title>",
            )
        self.assertIn("Cloudflare", str(ctx.exception))

    def test_aptoide_search_info_versions_and_download_with_md5_and_warning(self) -> None:
        apk_bytes = b"PK\x03\x04aptoide-fake-apk"
        apk_md5 = hashlib.md5(apk_bytes).hexdigest()
        old_bytes = b"PK\x03\x04aptoide-old-apk"
        old_md5 = hashlib.md5(old_bytes).hexdigest()

        meta_latest = {
            "info": {"status": "OK"},
            "data": {
                "id": 77599437,
                "name": "Example App",
                "package": "com.example.aptoide",
                "uname": "example-app",
                "size": len(apk_bytes),
                "developer": {"name": "Example Dev"},
                "store": {"name": "officialstore"},
                "urls": {"w": "https://example-app.en.aptoide.com/?store_name=officialstore&app_id=77599437"},
                "stats": {"downloads": 5000, "prating": {"avg": 4.5}},
                "file": {
                    "vername": "2.0.0",
                    "vercode": 200,
                    "md5sum": apk_md5,
                    "filesize": len(apk_bytes),
                    "path": "https://pool.apk.aptoide.com/officialstore/example-200.apk",
                    "signature": {"sha1": "AA:BB"},
                    "malware": {"rank": "UNKNOWN"},
                    "hardware": {"cpus": ["arm64-v8a"]},
                },
            },
        }
        versions_payload = {
            "info": {"status": "OK"},
            "list": [
                {
                    "id": 77599437,
                    "name": "Example App",
                    "package": "com.example.aptoide",
                    "store": {"name": "officialstore"},
                    "file": {
                        "vername": "2.0.0",
                        "vercode": 200,
                        "filesize": len(apk_bytes),
                        "md5sum": apk_md5,
                        "path": "",
                        "malware": {"rank": "UNKNOWN"},
                        "hardware": {"cpus": ["arm64-v8a"]},
                    },
                },
                {
                    "id": 77500001,
                    "name": "Example App",
                    "package": "com.example.aptoide",
                    "store": {"name": "altstore"},
                    "file": {
                        "vername": "1.9.0",
                        "vercode": 190,
                        "filesize": len(old_bytes),
                        "md5sum": old_md5,
                        "path": "",
                        "malware": {"rank": "WARNING"},
                        "hardware": {"cpus": ["arm64-v8a"]},
                    },
                },
            ],
        }
        meta_old = {
            "info": {"status": "OK"},
            "data": {
                "id": 77500001,
                "name": "Example App",
                "package": "com.example.aptoide",
                "uname": "example-app",
                "size": len(old_bytes),
                "store": {"name": "altstore"},
                "file": {
                    "vername": "1.9.0",
                    "vercode": 190,
                    "md5sum": old_md5,
                    "filesize": len(old_bytes),
                    "path": "",
                    "malware": {"rank": "WARNING"},
                    "hardware": {"cpus": ["arm64-v8a"]},
                },
            },
        }
        v3_old = {
            "status": "OK",
            "apk": {
                "id": 77500001,
                "path": "https://pool.apk.aptoide.com/altstore/example-190.apk",
            },
        }
        search_empty = {"info": {"status": "OK"}, "datalist": {"total": 0, "list": []}}
        search_hit = {
            "info": {"status": "OK"},
            "datalist": {
                "total": 1,
                "list": [
                    {
                        "id": 77599437,
                        "name": "Example App",
                        "package": "com.example.aptoide",
                        "uname": "example-app",
                        "size": len(apk_bytes),
                        "store": {"name": "officialstore"},
                        "developer": {"name": "Example Dev"},
                        "file": {
                            "vername": "2.0.0",
                            "vercode": 200,
                            "filesize": len(apk_bytes),
                            "malware": {"rank": "TRUSTED"},
                        },
                    }
                ],
            },
        }

        class FakeAptoideWeb:
            def request(self, url: str, **kwargs: Any) -> WebResponse:
                if "ws75.aptoide.com/api/7/apps/search" in url:
                    if "query=example-app" in url:
                        return WebResponse(200, url, {}, json.dumps(search_hit))
                    return WebResponse(200, url, {}, json.dumps(search_empty))
                if "web-api-cache.aptoide.com/search" in url:
                    return WebResponse(200, url, {}, json.dumps(search_hit))
                if "getMeta?package_name=com.example.aptoide" in url:
                    return WebResponse(200, url, {}, json.dumps(meta_latest))
                if "getMeta?app_id=77599437" in url:
                    return WebResponse(200, url, {}, json.dumps(meta_latest))
                if "getMeta?app_id=77500001" in url:
                    return WebResponse(200, url, {}, json.dumps(meta_old))
                if "getVersions?package_name=com.example.aptoide" in url:
                    return WebResponse(200, url, {}, json.dumps(versions_payload))
                if "webservices/3/getApkInfo/id:77500001/json" in url:
                    return WebResponse(200, url, {}, json.dumps(v3_old))
                raise GrapkNotFoundError(f"Not found: {url}")

            def download_file(self, url: str, dest: Path, **kwargs: Any) -> Any:
                dest.parent.mkdir(parents=True, exist_ok=True)
                data = old_bytes if "example-190.apk" in url else apk_bytes
                dest.write_bytes(data)
                return dest, {"content-length": str(len(data))}

        provider = AptoideProvider(web_client=FakeAptoideWeb())  # type: ignore[arg-type]
        adapter = GrapkAdapter(providers=[provider])

        # Search exercises ws75 -> web-api-cache fallback
        s_res = adapter.search("Example App", source=SOURCE_APTOIDE, limit=5)
        self.assertTrue(s_res["supported"])
        self.assertEqual(s_res["results"][0]["package_id"], "com.example.aptoide")
        self.assertEqual(s_res["results"][0]["title"], "Example App")

        # Subdomain URL resolves via search -> getMeta
        info_res = adapter.info("https://example-app.en.aptoide.com/app", source=SOURCE_APTOIDE)
        self.assertEqual(info_res["package_id"], "com.example.aptoide")
        self.assertEqual(len(info_res["versions"]), 2)

        # Latest download + UNKNOWN malware warning
        with tempfile.TemporaryDirectory() as tmp:
            dl_latest = adapter.download(
                "com.example.aptoide",
                source=SOURCE_APTOIDE,
                output_dir=Path(tmp),
                arch="arm64",
            )
            self.assertEqual(Path(dl_latest["apk_path"]).name, "com.example.aptoide-200.apk")
            self.assertTrue(dl_latest["md5_verified"])
            self.assertTrue(any("UNKNOWN" in w for w in dl_latest["warnings"]))

            # Historical version resolves app_id -> v3 getApkInfo fallback + WARNING malware rank warning
            dl_old = adapter.download(
                "https://example-app.en.aptoide.com/?store_name=officialstore&app_id=77599437",
                source=SOURCE_APTOIDE,
                output_dir=Path(tmp),
                version="1.9.0",
            )
            self.assertEqual(Path(dl_old["apk_path"]).name, "com.example.aptoide-190.apk")
            self.assertTrue(dl_old["md5_verified"])
            self.assertTrue(any("WARNING" in w for w in dl_old["warnings"]))

    def test_aptoide_md5_mismatch_raises_integrity_error(self) -> None:
        meta_bad = {
            "info": {"status": "OK"},
            "data": {
                "id": 999,
                "name": "Corrupt App",
                "package": "com.example.corrupt",
                "size": 10,
                "store": {"name": "store"},
                "file": {
                    "vername": "1.0",
                    "vercode": 10,
                    "md5sum": "00000000000000000000000000000000",
                    "filesize": 10,
                    "path": "https://pool.apk.aptoide.com/store/bad.apk",
                    "malware": {"rank": "TRUSTED"},
                },
            },
        }

        class BadMd5Web:
            def request(self, url: str, **kwargs: Any) -> WebResponse:
                return WebResponse(200, url, {}, json.dumps(meta_bad))

            def download_file(self, url: str, dest: Path, **kwargs: Any) -> Any:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"0123456789")
                return dest, {"content-length": "10"}

        adapter = GrapkAdapter(providers=[AptoideProvider(web_client=BadMd5Web())])  # type: ignore[arg-type]
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(GrapkIntegrityError) as ctx:
                adapter.download("com.example.corrupt", source=SOURCE_APTOIDE, output_dir=Path(tmp))
            self.assertIn("MD5 mismatch", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
