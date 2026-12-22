"""Static contracts of the front-end: markup, scripts and styles must agree with each other.

style.css and the scripts are shared byte-for-byte with the sibling studio, so they stay brand-neutral;
only index.html (name, request header, examples) and brand.css (accent colours) differ.
"""
import os
import re
import unittest
from collections import Counter
from html.parser import HTMLParser

import luna_studio

WEB = os.path.join(os.path.dirname(luna_studio.__file__), "web")
SCRIPTS = ("app.js", "workflow.js", "youtube.js")
SHARED = SCRIPTS + ("style.css",)


def read(name):
    with open(os.path.join(WEB, name), encoding="utf-8") as f:
        return f.read()


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags, self.buttons, self._button = [], [], None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        if tag == "button":
            self._button = [attrs, ""]

    def handle_data(self, data):
        if self._button:
            self._button[1] += data.strip()

    def handle_endtag(self, tag):
        if tag == "button" and self._button:
            self.buttons.append(tuple(self._button))
            self._button = None


class WebUiTest(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")
        self.page = Page(self.html)
        self.ids = [a["id"] for _, a in self.page.tags if a.get("id")]
        self.js = "\n".join(read(n) for n in SCRIPTS)

    def test_ids_are_unique(self):
        self.assertEqual([i for i, n in Counter(self.ids).items() if n > 1], [])

    def test_every_id_used_by_scripts_exists(self):
        used = set(re.findall(r"""\$\(['"]#([\w-]*\w)['"]""", self.js))
        generated = set(re.findall(r'id="([\w-]+)"', self.js))
        self.assertGreater(len(used), 50)
        self.assertEqual(sorted(used - set(self.ids) - generated), [])

    def test_every_icon_is_defined(self):
        used = set(re.findall(r'href="#(i-[\w-]+)"', self.html))
        used |= {"i-" + n for n in re.findall(r"""\bicon\('([\w-]+)'""", self.js)}
        self.assertTrue(used)
        self.assertEqual(sorted(used - set(self.ids)), [])

    def test_icon_only_buttons_have_a_label(self):
        bad = [a for a, text in self.page.buttons if not text and not a.get("aria-label")]
        self.assertEqual(bad, [])

    def test_dialogs_are_native(self):
        self.assertNotIn('class="modal"', self.html)
        for name in ("folder", "script", "video", "meta", "season", "script-dir", "schedule"):
            self.assertIn(("dialog", name + "-dialog"), [(t, a.get("id")) for t, a in self.page.tags])

    def test_shared_files_are_brand_neutral(self):
        for name in SHARED:
            self.assertIsNone(re.search(r"luna|story[ _-]?studio", read(name), re.I), name)
        self.assertIn('name="studio-header"', self.html)
        self.assertIn("/static/brand.css", self.html)

    def test_css_variables_are_defined(self):
        css = read("style.css") + read("brand.css")
        used = set(re.findall(r"var\((--[\w-]+)\)", css + self.html))
        self.assertEqual(sorted(used - set(re.findall(r"(--[\w-]+)\s*:", css))), [])


if __name__ == "__main__":
    unittest.main()
