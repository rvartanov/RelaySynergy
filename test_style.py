"""The interface uses the vendored design system: own styles hold tokens only."""

import re
import unittest
from pathlib import Path

WEB = Path(__file__).parent / "web"
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch|lab|lch)\(|(?<![-\w])(?:white|black)(?![-\w])")


class DesignSystem(unittest.TestCase):
    def test_own_styles_use_tokens(self):
        for name in ("style.css", "settings.css"):
            css = (WEB / name).read_text(encoding="utf-8")
            self.assertFalse(COLOUR.findall(css), f"{name}: use a design-system token")

    def test_scripts_hold_no_colours(self):
        for path in WEB.glob("*.js"):
            self.assertFalse(re.findall(r'"#[0-9a-fA-F]{3,8}"', path.read_text(encoding="utf-8")), path.name)

    def test_version_is_recorded(self):
        record = (WEB / "ds" / "DESIGN-SYSTEM-VERSION").read_text(encoding="utf-8")
        self.assertRegex(record, r"^version: \d+\.\d+\.\d+\ncommit: [0-9a-f]{40}\n$")

    def test_pages_load_tokens_first(self):
        for name in ("index.html", "settings.html"):
            html = (WEB / name).read_text(encoding="utf-8")
            order = [html.find(f'href="/{css}"') for css in ("ds/tokens.css", "ds/base.css", "style.css")]
            self.assertTrue(-1 < order[0] < order[1] < order[2], name)

    def test_vendored_files_are_served(self):
        from server import PublicAssets

        self.assertTrue({"ds/tokens.css", "ds/base.css"} <= PublicAssets.files)

    def test_icons_are_the_approved_ones_and_served(self):
        from server import PublicAssets

        for icon in (WEB / "icons").iterdir():
            self.assertIn(f"icons/{icon.name}", PublicAssets.files)
            if icon.name != "megavibe.svg":
                self.assertEqual(icon.read_bytes(), (WEB.parent / "brand" / "icons" / icon.name).read_bytes(), icon.name)
        used = re.findall(r'"/(icons/[^"]+)"', "".join(
            (WEB / name).read_text(encoding="utf-8")
            for name in ("index.html", "settings.html", "icons/manifest.webmanifest")
        ))
        self.assertTrue(used)
        self.assertLessEqual(set(used), PublicAssets.files)


if __name__ == "__main__":
    unittest.main()
