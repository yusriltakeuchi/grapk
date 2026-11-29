"""Validation tests for skill metadata, branding consistency, and packaging."""

from __future__ import annotations

import json
import re
import unittest

import _load  # noqa: F401
from _load import REPO_ROOT


class TestSkillPackaging(unittest.TestCase):
    def test_skill_md_frontmatter_and_references(self) -> None:
        skill_dir = REPO_ROOT / "skills" / "grapk"
        skill_md = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_md.startswith("---\n"))
        self.assertRegex(skill_md, r"(?m)^name:\s*grapk\s*$")
        self.assertRegex(skill_md, r"(?m)^description:\s*.+$")

        for ref_name in (
            "engine-reference.md",
            "source-routing.md",
            "security-and-integrity.md",
            "supported-sources.md",
            "troubleshooting.md",
            "compatibility.md",
        ):
            self.assertTrue((skill_dir / "references" / ref_name).is_file(), f"Missing {ref_name}")
            self.assertIn(f"references/{ref_name}", skill_md)

        self.assertTrue((skill_dir / "scripts" / "grapk.py").is_file())

    def test_plugin_manifests_valid_json(self) -> None:
        for rel in (".claude-plugin/plugin.json", ".claude-plugin/marketplace.json"):
            data = json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))
            self.assertEqual(data["name"], "grapk")

    def test_consistent_grapk_branding(self) -> None:
        forbidden = re.compile(r"\b(GrAPK|GRAPK|GrapK|GrApK)\b")
        targets = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "CONTRIBUTING.md",
            REPO_ROOT / "CHANGELOG.md",
            REPO_ROOT / "skills" / "grapk" / "SKILL.md",
            *(REPO_ROOT / "skills" / "grapk" / "references").glob("*.md"),
            *(REPO_ROOT / "docs").glob("*.md"),
        ]
        for path in targets:
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(
                forbidden.search(text),
                f"Inconsistent Grapk capitalization found in {path}",
            )


if __name__ == "__main__":
    unittest.main()
