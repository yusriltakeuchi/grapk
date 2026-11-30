"""Unit tests for the extensible GrapkAdapter and SamsungGalaxyStoreProvider."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

import _load  # noqa: F401
from grapk_lib.download_manager import DownloadManager
from grapk_lib.engines.apkeep import ApkeepAdapter
from grapk_lib.engines.goopdl import GoopdlAdapter
from grapk_lib.engines.grapk import (
    GrapkAdapter,
    GrapkSourceProvider,
    SamsungGalaxyStoreProvider,
)
from grapk_lib.models import (
    ENGINE_GRAPK,
    GrapkIntegrityError,
    GrapkNotFoundError,
    GrapkValidationError,
    ProcessOutput,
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


if __name__ == "__main__":
    unittest.main()
