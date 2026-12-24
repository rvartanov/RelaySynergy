"""The shared standards (docs/standards.md): the page stays true to the repository."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).parent
PAGE = (ROOT / "docs" / "standards.md").read_text(encoding="utf-8")


class Standards(unittest.TestCase):
    def test_applied_versions_are_recorded_for_the_check_from_outside(self):
        # The format is read by the check in the repository of the standards.
        rows = re.findall(r"^\|\s*`((?:docs|templates)/[\w.-]+\.md)`\s*\|\s*`([0-9a-f]{64})`\s*\|", PAGE, re.M)
        self.assertEqual(
            [path for path, _ in rows],
            ["docs/shared-standards.md", "docs/security-baseline.md", "docs/notifications.md", "templates/AGENTS.md",
             "templates/CHANGELOG.md"],
        )

    def test_every_file_the_page_names_exists(self):
        ours = PAGE.split("## How the app meets them", 1)[1]
        named = {ROOT / name for name in re.findall(r"`([\w./-]+(?:\.(?:py|js|mjs|sh|yml|lock|md)|/))`", ours)}
        named |= {ROOT / "docs" / link for link in re.findall(r"\]\(([\w./-]+)\)", PAGE)}
        self.assertGreater(len(named), 20)
        self.assertEqual([str(path) for path in named if not path.exists()], [])

    def test_agent_rules_and_security_page_point_to_the_standards(self):
        self.assertEqual((ROOT / "CLAUDE.md").read_text(encoding="utf-8").strip(), "@AGENTS.md")
        for name in ("AGENTS.md", "SECURITY.md"):
            self.assertIn("docs/standards.md", (ROOT / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
