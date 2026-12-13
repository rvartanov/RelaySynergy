"""The Dutch catalogue covers every interface text, and nothing in it is stale."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).parent
WEB = ROOT / "web"
LITERAL = r'"((?:[^"\\]|\\.)*)"'
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def catalogue():
    return json.loads((WEB / "i18n" / "nl.json").read_text(encoding="utf-8"))


def used_keys():
    """English texts passed to t(...) as string literals, also inside a ? : choice."""
    keys = set()
    for path in WEB.glob("*.js"):
        source = path.read_text(encoding="utf-8")
        for call in re.finditer(r"\bt\(", source):
            head = source[call.end() : call.end() + 400]
            first = re.match(r"\s*" + LITERAL, head)
            if first:
                keys.add(json.loads('"' + first.group(1) + '"'))
                continue
            choice = re.match(r"\s*[\w.() !]+\?\s*" + LITERAL + r"\s*:\s*" + LITERAL, head)
            if choice:
                keys.update(json.loads('"' + g + '"') for g in choice.groups())
    return keys


def page_keys():
    """Texts of the sign-in form that translateAuth looks up by element id."""
    html = (WEB / "index.html").read_text(encoding="utf-8")
    auth = (WEB / "auth.js").read_text(encoding="utf-8")
    ids = re.search(r"for \(const id of \[(.*?)\]\)", auth, re.S).group(1)
    keys = set()
    for element in re.findall(r'"([\w-]+)"', ids):
        keys.add(re.search(r'id="' + element + r'"[^>]*>([^<]+)<', html).group(1).strip())
    return keys


class Catalogue(unittest.TestCase):
    def test_every_text_has_dutch(self):
        missing = (used_keys() | page_keys()) - set(catalogue())
        self.assertFalse(missing, f"add to web/i18n/nl.json: {sorted(missing)}")

    def test_no_stale_entries(self):
        # A key may also be a message the server sends (shown through t(err.message)).
        sources = "".join(p.read_text(encoding="utf-8") for p in [*WEB.glob("*.js"), *WEB.glob("*.html"), *ROOT.glob("*.py")])
        stale = [key for key in catalogue() if key not in sources and json.dumps(key)[1:-1] not in sources]
        self.assertFalse(stale, f"no longer used: {stale}")

    def test_placeholders_match(self):
        for en, nl in catalogue().items():
            self.assertEqual(sorted(PLACEHOLDER.findall(en)), sorted(PLACEHOLDER.findall(nl)), en)
            self.assertTrue(nl.strip(), en)

    def test_catalogue_is_served(self):
        from server import PublicAssets

        self.assertIn("i18n/nl.json", PublicAssets.files)
        self.assertIn("i18n.js", PublicAssets.files)


if __name__ == "__main__":
    unittest.main()
