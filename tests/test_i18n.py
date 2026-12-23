# SPDX-License-Identifier: MPL-2.0
"""Multilingual translation completeness, inline HTML safety, and render verification of every page."""

import json
import re
import sys
import tempfile
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import i18n_site  # noqa: E402
import render_site  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_INLINE_TAGS = frozenset({"a", "b", "code", "span"})


class _FragmentInspector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.stack = []
        self.links = []
        self.codes = []
        self.classes = []
        self._code_buf = None

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED_INLINE_TAGS:
            raise AssertionError(f"Disallowed inline tag <{tag}>")
        self.stack.append(tag)
        attr_map = dict(attrs)
        if tag == "a":
            self.links.append(attr_map.get("href"))
        if tag == "code":
            self._code_buf = []
        if "class" in attr_map:
            self.classes.append((tag, attr_map["class"]))

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            raise AssertionError(f"Unbalanced tag </{tag}> (stack={self.stack})")
        self.stack.pop()
        if tag == "code" and self._code_buf is not None:
            self.codes.append("".join(self._code_buf))
            self._code_buf = None

    def handle_data(self, data):
        if self._code_buf is not None:
            self._code_buf.append(data)

    def close(self):
        super().close()
        if self.stack:
            raise AssertionError(f"Unclosed tags: {self.stack}")


def _inspect_fragment(fragment):
    parser = _FragmentInspector()
    parser.feed(fragment)
    parser.close()
    return Counter(parser.links), Counter(parser.codes), Counter(parser.classes)


class _RenderedPageInspector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.html_attrs = {}
        self.canonicals = []
        self.alternates = {}
        self.og_type = None
        self.og_locale = None
        self.og_url = None
        self.urls = []
        self.leftover_i18n = []
        self.comments = []
        self.scripts = []
        self._cur_script = None
        self._script_buf = []

    def _on_start(self, tag, attrs):
        attr_map = dict(attrs)
        for name, _ in attrs:
            if name.startswith("data-i18n"):
                self.leftover_i18n.append((tag, name))
        if tag == "html":
            self.html_attrs = attr_map
        elif tag == "link":
            rel = attr_map.get("rel")
            if rel == "canonical":
                self.canonicals.append(attr_map.get("href"))
            elif rel == "alternate" and "hreflang" in attr_map:
                self.alternates[attr_map["hreflang"]] = attr_map.get("href")
        elif tag == "meta":
            prop = attr_map.get("property")
            if prop == "og:type":
                self.og_type = attr_map.get("content")
            elif prop == "og:locale":
                self.og_locale = attr_map.get("content")
            elif prop == "og:url":
                self.og_url = attr_map.get("content")
        for attr in ("href", "src", "data-src", "poster"):
            if attr_map.get(attr) is not None:
                self.urls.append((tag, attr, attr_map[attr]))
        if attr_map.get("srcset"):
            for part in attr_map["srcset"].split(","):
                tokens = part.strip().split()
                if tokens:
                    self.urls.append((tag, "srcset", tokens[0]))

    def handle_starttag(self, tag, attrs):
        self._on_start(tag, attrs)
        if tag == "script":
            self._cur_script = dict(attrs)
            self._script_buf = []

    def handle_startendtag(self, tag, attrs):
        self._on_start(tag, attrs)

    def handle_data(self, data):
        if self._cur_script is not None:
            self._script_buf.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._cur_script is not None:
            self.scripts.append((self._cur_script, "".join(self._script_buf)))
            self._cur_script = None
            self._script_buf = []

    def handle_comment(self, data):
        self.comments.append(data.strip())


class TranslationCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.translations = i18n_site.load_translations(ROOT / "i18n")
        cls.html_sources = {
            page: (ROOT / "site" / page).read_text(encoding="utf-8")
            for page in i18n_site.PAGES
        }
        cls.en_entries = {}
        cls.html_keys = set()
        for page, text in cls.html_sources.items():
            for key, kind, value in i18n_site.extract_html_keys(text):
                norm = " ".join(value.split())
                if key in cls.en_entries:
                    assert cls.en_entries[key] == norm, f"Conflicting English text for {key}"
                cls.en_entries[key] = norm
                if kind == "html":
                    cls.html_keys.add(key)
        cls.en_keys = set(cls.en_entries) | {"index.ld.description"}

    def test_all_languages_complete_and_without_orphans(self):
        required_categories = {"system", "game", "emulator", "tool"}
        required_ui_apps = {
            "comingSoon", "beta", "version", "details", "groupTools", "groupGames", "size", "released", "licence",
            "packageFile", "betaFile", "source", "releaseNotes", "evoNbt", "originalNbt", "originalFile", "entryNav2",
            "loadFailedBefore", "loadFailedOr", "loadFailedGithub", "loadFailedAfter",
        }
        apps_manifest = json.loads((ROOT / "apps.json").read_text(encoding="utf-8"))["apps"]
        non_manager_apps = [a for a in apps_manifest if a["id"] != "manager"]

        for code, data in self.translations.items():
            strings = data["strings"]
            self.assertEqual(set(strings), self.en_keys, f"{code}: key mismatch")
            for key, val in strings.items():
                self.assertIsInstance(val, str, f"{code}/{key}")
                self.assertTrue(val.strip(), f"{code}/{key} is empty")

            ui = data["ui"]
            self.assertTrue(ui.get("langPickerLabel", "").strip(), f"{code}: empty langPickerLabel")
            self.assertEqual(set(ui["categories"]), required_categories, f"{code}: categories mismatch")
            self.assertTrue(all(v.strip() for v in ui["categories"].values()), f"{code}: empty category")
            self.assertEqual(set(ui["apps"]), required_ui_apps, f"{code}: ui.apps mismatch")
            self.assertTrue(all(v.strip() for v in ui["apps"].values()), f"{code}: empty ui.apps value")
            for templ_key in ("version", "packageFile", "betaFile"):
                self.assertIn("{version}", ui["apps"][templ_key], f"{code}: missing {{version}} in {templ_key}")

            apps = data["apps"]
            for app in non_manager_apps:
                app_id = app["id"]
                self.assertIn(app_id, apps, f"{code}: missing app {app_id}")
                self.assertTrue(apps[app_id].get("summary", "").strip(), f"{code}: missing summary for {app_id}")
                if app.get("title") and app["title"] != app["name"]:
                    self.assertTrue(apps[app_id].get("title", "").strip(), f"{code}: missing title for {app_id}")

    def test_inline_html_fragments_match_english_links_and_code(self):
        en_signatures = {key: _inspect_fragment(self.en_entries[key]) for key in self.html_keys}
        for code, data in self.translations.items():
            for key in self.html_keys:
                self.assertEqual(
                    _inspect_fragment(data["strings"][key]),
                    en_signatures[key],
                    f"{code}/{key} HTML tags/hrefs/code mismatch",
                )


class MultilingualSiteRenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.output = Path(cls.tmp.name) / "_site"
        apps_manifest = json.loads((ROOT / "apps.json").read_text(encoding="utf-8"))["apps"]
        catalog_apps = []
        for entry in apps_manifest:
            is_mgr = entry["id"] == "manager"
            catalog_apps.append({
                "id": entry["id"],
                "name": entry["name"],
                "summary": entry["summary"],
                "repo": entry["repo"],
                "license": entry["license"],
                "category": entry["category"],
                "icon": entry.get("icon"),
                "title": entry.get("title"),
                "cover": entry.get("cover"),
                "guide": entry.get("guide"),
                "featured": entry.get("featured", False),
                "releases": [{
                    "version": "1.0.0",
                    "sequence": "1000000",
                    "prerelease": False,
                    "date": "2026-12-01T00:00:00Z",
                    "page": f"https://github.com/{entry['repo']}/releases/tag/v1.0.0",
                    "compat": "nbt-evo-dev",
                    "bridge": None if is_mgr else "1.7",
                    "properties": [],
                    "text": [],
                    "uses": None if is_mgr else ["show"],
                    "notes": [],
                    "files": [{
                        "name": f"{entry['id']}-1.0.0.{'nbtr' if is_mgr else 'nbt'}",
                        "url": f"https://github.com/{entry['repo']}/releases/download/v1.0.0/pkg",
                        "size": 123456,
                        "sha256": "0" * 64,
                        "version": "1.0.0",
                        "sequence": "1000000",
                        "format": "NBTRLS4" if is_mgr else "NBTMGR2",
                    }],
                }],
            })
        cls.catalog = {"schema": 1, "generated": "2026-12-07T00:00:00Z", "apps": catalog_apps}
        render_site.render(cls.catalog, ROOT / "site", cls.output)
        cls.translations = i18n_site.load_translations(ROOT / "i18n")
        cls.all_metas = i18n_site.build_metas(cls.translations)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_all_pages_and_no_i18n_folder(self):
        self.assertFalse((self.output / "i18n").exists())
        self.assertTrue((self.output / "catalog.json").is_file())
        self.assertTrue((self.output / ".nojekyll").is_file())
        self.assertTrue((self.output / "lang.js").is_file())
        for meta in self.all_metas:
            code = meta["code"]
            for page_name in i18n_site.PAGES:
                path = self.output / page_name if code == "en" else self.output / code / page_name
                self.assertTrue(path.is_file(), f"Missing rendered page {path}")

    def test_rendered_pages_metadata_links_and_assets(self):
        versioned_pattern = re.compile(r"^(?:\.\./)?(style\.css|apps\.js|beta\.js|clips\.js|lang\.js)\?v=[0-9a-f]{12}$")
        for meta in self.all_metas:
            code = meta["code"]
            for page_name in i18n_site.PAGES:
                path = self.output / page_name if code == "en" else self.output / code / page_name
                html_text = path.read_text(encoding="utf-8")
                inspector = _RenderedPageInspector()
                inspector.feed(html_text)
                inspector.close()

                self.assertEqual(inspector.leftover_i18n, [], f"{path}: leftover data-i18n")
                self.assertNotIn("lang-picker", inspector.comments, f"{path}: unreplaced lang-picker")

                self.assertEqual(inspector.html_attrs.get("lang"), meta["htmlLang"], str(path))
                self.assertEqual(inspector.html_attrs.get("data-lang"), code, str(path))
                self.assertEqual(inspector.html_attrs.get("data-page"), i18n_site.page_slug(page_name), str(path))
                self.assertEqual(inspector.html_attrs.get("data-root"), "" if code == "en" else "../", str(path))

                expected_canon = i18n_site.canonical_url(code, page_name)
                self.assertEqual(inspector.canonicals, [expected_canon], str(path))
                expected_alts = {m["hreflang"]: i18n_site.canonical_url(m["code"], page_name) for m in self.all_metas}
                expected_alts["x-default"] = i18n_site.canonical_url("en", page_name)
                self.assertEqual(inspector.alternates, expected_alts, str(path))
                if inspector.og_type:
                    self.assertEqual(inspector.og_locale, meta["ogLocale"], str(path))
                if inspector.og_url:
                    self.assertEqual(inspector.og_url, expected_canon, str(path))

                # Resolve every relative URL and check versioned asset query strings.
                for tag, attr, url in inspector.urls:
                    if url.startswith(("https://", "http://", "#")):
                        continue
                    parsed = urllib.parse.urlsplit(url)
                    rel_path = parsed.path
                    if any(rel_path == name or rel_path.endswith("/" + name) for name in i18n_site.VERSIONED_FILES):
                        self.assertRegex(url, versioned_pattern, f"{path}: {tag}[{attr}]={url}")
                    target = (path.parent / (rel_path or ".")).resolve()
                    self.assertTrue(
                        str(target).startswith(str(self.output.resolve())),
                        f"{path}: escapes output root: {url}",
                    )
                    if target.is_dir():
                        self.assertTrue((target / "index.html").is_file(), f"{path}: broken dir link {url}")
                    else:
                        self.assertTrue(target.is_file(), f"{path}: broken link {url} -> {target}")

                if page_name == "index.html":
                    ld_scripts = [body for attrs, body in inspector.scripts if attrs.get("type") == "application/ld+json"]
                    self.assertEqual(len(ld_scripts), 1, str(path))
                    ld_doc = json.loads(ld_scripts[0])
                    faq_node = next(n for n in ld_doc["@graph"] if n.get("@type") == "FAQPage")
                    self.assertEqual(len(faq_node["mainEntity"]), len(i18n_site.INDEX_FAQ_LD_KEYS))

                    i18n_scripts = [body for attrs, body in inspector.scripts if attrs.get("id") == "site-i18n"]
                    if code == "en":
                        self.assertEqual(len(i18n_scripts), 0, str(path))
                    else:
                        self.assertEqual(len(i18n_scripts), 1, str(path))
                        payload = json.loads(i18n_scripts[0])
                        self.assertEqual(payload["locale"], meta["dateLocale"])

    def test_sitemap_lists_all_urls_with_alternates(self):
        sitemap_text = (self.output / "sitemap.xml").read_text(encoding="utf-8")
        root = ET.fromstring(sitemap_text)
        ns = {
            "sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
            "xhtml": "http://www.w3.org/1999/xhtml",
        }
        urls = root.findall("sm:url", ns)
        self.assertEqual(len(urls), len(i18n_site.PAGES) * len(i18n_site.LANGUAGES))
        locs = {u.find("sm:loc", ns).text for u in urls}
        expected_locs = {
            i18n_site.canonical_url(m["code"], p)
            for m in self.all_metas
            for p in i18n_site.PAGES
        }
        self.assertEqual(locs, expected_locs)
        for u in urls:
            links = {el.attrib["hreflang"]: el.attrib["href"] for el in u.findall("xhtml:link", ns)}
            self.assertEqual(set(links), {*(m["hreflang"] for m in self.all_metas), "x-default"})

    def test_validation_guards(self):
        with self.assertRaises(ValueError):
            i18n_site.extract_html_keys('<div data-i18n="a"><span data-i18n="b">x</span></div>')
        with self.assertRaises(KeyError):
            i18n_site.render_page(
                '<!doctype html><html><head><link rel="canonical" href="https://nbtfoundry.github.io/"></head><body><!-- lang-picker --><p data-i18n="missing.key">x</p></body></html>',
                "index.html",
                "fr",
                {"meta": self.translations["fr"]["meta"], "ui": self.translations["fr"]["ui"], "apps": {}, "strings": {}},
                self.all_metas,
                {},
            )


if __name__ == "__main__":
    unittest.main()
