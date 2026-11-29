"""Security, credential redaction, path safety, and guardrail tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _load  # noqa: F401
from grapk_lib.engines.apkeep import ApkeepAdapter
from grapk_lib.models import GrapkSecurityError, GrapkValidationError, ProcessOutput
from grapk_lib.process import (
    SKILL_DIR,
    redact_secrets,
    run_subprocess,
    sanitize_output_dir,
    validate_package_id,
    validate_version,
)
from grapk_lib.router import ensure_not_silent_google_play_apkeep


class TestSecurity(unittest.TestCase):
    def test_apkpure_blocked_without_ack(self) -> None:
        adapter = ApkeepAdapter(binary="/usr/local/bin/apkeep")
        with self.assertRaises(GrapkSecurityError):
            adapter.build_download_argv(
                "com.example.app",
                source="apk-pure",
                output_dir=Path("/tmp/out"),
                acknowledge_apkpure_risk=False,
            )

    def test_apkpure_allowed_with_explicit_ack(self) -> None:
        adapter = ApkeepAdapter(binary="/usr/local/bin/apkeep")
        argv = adapter.build_download_argv(
            "com.example.app",
            source="apk-pure",
            output_dir=Path("/tmp/out"),
            acknowledge_apkpure_risk=True,
        )
        self.assertIn("-d", argv)
        self.assertIn("apk-pure", argv)
        self.assertTrue(any("acknowledge_dangers=true" in part for part in argv))

    def test_no_accidental_google_play_apkeep(self) -> None:
        with self.assertRaises(GrapkSecurityError):
            ensure_not_silent_google_play_apkeep(["apkeep", "-a", "com.foo.bar", "."], allow_fallback=False)
        with self.assertRaises(GrapkSecurityError):
            ensure_not_silent_google_play_apkeep(
                ["apkeep", "-a", "com.foo.bar", "-d", "google-play", "."],
                allow_fallback=False,
            )

    def test_secret_redaction(self) -> None:
        sample = (
            "Error using --auth-token ya29.a0AfH6SMFakeSecretToken123 and "
            "oauth2_4/SomeSecretCookieValue GOOPDL_AAS_TOKEN=aas_et/AK23456"
        )
        cleaned = redact_secrets(sample)
        self.assertNotIn("ya29.a0AfH6SMFakeSecretToken123", cleaned)
        self.assertNotIn("SomeSecretCookieValue", cleaned)
        self.assertNotIn("AK23456", cleaned)

    def test_subprocess_uses_shell_false(self) -> None:
        with mock.patch("grapk_lib.process.subprocess.run") as mocked_run:
            mocked_run.return_value = mock.Mock(returncode=0, stdout="ok", stderr="")
            out = run_subprocess(["echo", "hello"])
            self.assertIsInstance(out, ProcessOutput)
            _, kwargs = mocked_run.call_args
            self.assertIs(kwargs["shell"], False)

    def test_refuses_saving_inside_skill_dir(self) -> None:
        inside = SKILL_DIR / "downloads"
        with self.assertRaises(GrapkSecurityError):
            sanitize_output_dir(str(inside), skill_dir=SKILL_DIR)

    def test_rejects_malicious_package_and_version_inputs(self) -> None:
        with self.assertRaises(GrapkValidationError):
            validate_package_id("com.foo.bar; rm -rf /")
        with self.assertRaises(GrapkValidationError):
            validate_version("../../etc/passwd")
        with self.assertRaises(GrapkValidationError):
            validate_version("1.0 && whoami")

    def test_does_not_delete_existing_user_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / "google-play" / "com.example.app" / "10"
            existing.mkdir(parents=True)
            sentinel = existing / "user_note.txt"
            sentinel.write_text("keep me", encoding="utf-8")

            from grapk_lib.download_manager import allocate_download_dir

            allocated = allocate_download_dir(
                Path(tmp),
                source_id="google-play",
                package_id="com.example.app",
                version_label="10",
            )
            self.assertNotEqual(allocated, existing)
            self.assertTrue(sentinel.exists())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep me")


if __name__ == "__main__":
    unittest.main()
