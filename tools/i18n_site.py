#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Static multilingual rendering and sitemap generation for the NBTFoundry website."""

import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

SITE_URL = "https://nbtfoundry.github.io"
PAGES = (
    "index.html",
    "install.html",
    "compatibility.html",
    "android-auto.html",
    "games.html",
    "developers.html",
    "beta.html",
    "privacy.html",
    "troubleshooting.html",
)
LANGUAGES = ("en", "fr", "de", "it", "es", "zh", "ja", "cs", "pl", "pt", "ru", "ko", "zh-TW")
EN_META = {
    "code": "en",
    "htmlLang": "en",
    "hreflang": "en",
    "ogLocale": "en_US",
    "dateLocale": "en-US",
    "name": "English",
    "pickerLabel": "EN",
    "langPickerLabel": "Language: English",
}
ROOT_PREFIXES = ("assets/", "screens/", "icons/", "notices/")
ROOT_FILES = ("catalog.json", "style.css", "apps.js", "beta.js", "clips.js", "lang.js")
VERSIONED_FILES = ("style.css", "apps.js", "beta.js", "clips.js", "lang.js")
INDEX_FAQ_LD_KEYS = (
    ("index.faq.q1", "index.faq.a1"),
    ("index.faq.q2", "index.faq.a2"),
    ("index.faq.q3", "index.faq.a3"),
    ("index.faq.q4", "index.faq.a4"),
    ("index.faq.q9", "index.faq.a9"),
    ("index.faq.q10", "index.faq.a10"),
    ("index.faq.q11", "index.faq.a11"),
)
VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)
I18N_ATTRS = frozenset({"data-i18n", "data-i18n-html", "data-i18n-content", "data-i18n-alt", "data-i18n-aria-label"})
TAG_STRIP_RE = re.compile(r"<[^>]+>")


def _attr_escape(value):
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _format_start_tag(tag, attrs, self_closing=False):
    parts = [tag]
    for name, value in attrs:
        if value is None:
            parts.append(name)
        else:
            parts.append(f'{name}="{_attr_escape(value)}"')
    return f"<{' '.join(parts)}{'/>' if self_closing else '>'}"


def _line_offsets(text):
    offsets = [0]
    for line in text.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    return offsets


def _strip_tags_plain(fragment):
    return " ".join(html.unescape(TAG_STRIP_RE.sub("", fragment)).split())


def _safe_script_json(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def load_translations(i18n_dir):
    """Loads i18n/<code>.json for every language but English and validates their top-level structure."""
    i18n_path = Path(i18n_dir)
    translations = {}
    for code in LANGUAGES:
        if code == "en":
            continue
        path = i18n_path / f"{code}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in ("meta", "ui", "apps", "strings"):
            if key not in data:
                raise ValueError(f"{path}: missing {key!r}")
        if data["meta"].get("code") != code:
            raise ValueError(f"{path}: meta.code mismatch")
        translations[code] = data
    return translations


def build_metas(translations):
    """Returns ordered metadata list for all supported languages (English first)."""
    metas = [dict(EN_META)]
    for code in LANGUAGES:
        if code == "en":
            continue
        data = translations[code]
        meta = dict(data["meta"])
        meta["langPickerLabel"] = data["ui"]["langPickerLabel"]
        metas.append(meta)
    return metas


def page_slug(page_name):
    return "" if page_name == "index.html" else page_name


def canonical_url(lang_code, page_name):
    slug = page_slug(page_name)
    return f"{SITE_URL}/{slug}" if lang_code == "en" else f"{SITE_URL}/{lang_code}/{slug}"


def picker_href(current_code, target_code, page_name):
    slug = page_slug(page_name)
    if current_code == "en":
        return (slug or "./") if target_code == "en" else f"{target_code}/{slug}"
    if target_code == "en":
        return f"../{slug}"
    if target_code == current_code:
        return slug or "./"
    return f"../{target_code}/{slug}"


def render_lang_picker(current_code, page_name, metas, aria_label):
    current = next(m for m in metas if m["code"] == current_code)
    items = []
    for meta in metas:
        href = picker_href(current_code, meta["code"], page_name)
        current_attr = ' aria-current="page"' if meta["code"] == current_code else ""
        items.append(
            f'<li><a href="{_attr_escape(href)}" data-lang="{meta["code"]}" '
            f'lang="{meta["htmlLang"]}" hreflang="{meta["hreflang"]}"{current_attr}>'
            f'{html.escape(meta["name"], quote=False)}</a></li>'
        )
    return (
        '<details class="lang-picker">'
        f'<summary aria-label="{_attr_escape(aria_label)}">'
        '<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true">'
        '<circle cx="8" cy="8" r="6.2"/>'
        '<ellipse cx="8" cy="8" rx="3" ry="6.2"/>'
        '<path d="M2 8h12"/>'
        '</svg>'
        f'<span>{html.escape(current["pickerLabel"], quote=False)}</span>'
        '</summary>'
        f'<ul class="lang-menu">{"".join(items)}</ul>'
        '</details>'
    )


class _KeyExtractor(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.offsets = _line_offsets(text)
        self.stack = []
        self.entries = []

    def _pos(self):
        line, col = self.getpos()
        return self.offsets[line - 1] + col

    def handle_starttag(self, tag, attrs):
        self._on_start(tag, attrs, self_closing=(tag in VOID_TAGS))

    def handle_startendtag(self, tag, attrs):
        self._on_start(tag, attrs, self_closing=True)

    def _on_start(self, tag, attrs, self_closing):
        attr_map = dict(attrs)
        start = self._pos()
        raw = self.get_starttag_text()
        content_start = start + len(raw)

        for attr_name in ("data-i18n-content", "data-i18n-alt", "data-i18n-aria-label"):
            if attr_name in attr_map:
                target = attr_name[len("data-i18n-"):]
                self.entries.append((attr_map[attr_name], "attr", attr_map.get(target, "")))

        if "data-i18n" in attr_map and "data-i18n-html" in attr_map:
            raise ValueError(f"Element <{tag}> has both data-i18n and data-i18n-html")

        kind = "text" if "data-i18n" in attr_map else ("html" if "data-i18n-html" in attr_map else None)
        key = attr_map.get("data-i18n") or attr_map.get("data-i18n-html")
        if kind and any(item[2] is not None for item in self.stack):
            raise ValueError(f"Nested i18n key {key!r} inside <{tag}>")

        if not self_closing:
            self.stack.append((tag, content_start, (key, kind) if kind else None))

    def handle_endtag(self, tag):
        end = self._pos()
        while self.stack:
            top_tag, content_start, info = self.stack.pop()
            if top_tag == tag:
                if info:
                    key, kind = info
                    inner = self.text[content_start:end]
                    if kind == "text":
                        inner = html.unescape(inner)
                    self.entries.append((key, kind, inner))
                break


def extract_html_keys(html_text):
    """Returns list of (key, kind, source_value) tuples from an annotated HTML document."""
    parser = _KeyExtractor(html_text)
    parser.feed(html_text)
    parser.close()
    return parser.entries


def _apply_edits(text, edits):
    """Applies non-overlapping (start, end, replacement) edits."""
    ordered = sorted(edits, key=lambda item: (item[0], item[1]))
    for idx in range(1, len(ordered)):
        if ordered[idx][0] < ordered[idx - 1][1]:
            raise ValueError(f"Overlapping edits: {ordered[idx - 1]} and {ordered[idx]}")
    out = []
    cursor = 0
    for start, end, replacement in ordered:
        out.append(text[cursor:start])
        out.append(replacement)
        cursor = end
    out.append(text[cursor:])
    return "".join(out)


class _Pass1Parser(HTMLParser):
    def __init__(self, text, page_name, lang_code, meta, translation, all_metas):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.offsets = _line_offsets(text)
        self.page_name = page_name
        self.lang_code = lang_code
        self.meta = meta
        self.translation = translation
        self.strings = translation["strings"] if translation else {}
        self.all_metas = all_metas
        self.stack = []
        self.edits = []
        self.picker_found = False

    def _pos(self):
        line, col = self.getpos()
        return self.offsets[line - 1] + col

    def _require(self, key):
        if key not in self.strings:
            raise KeyError(f"{self.lang_code}/{self.page_name}: missing key {key!r}")
        return self.strings[key]

    def handle_comment(self, data):
        if data.strip() != "lang-picker":
            return
        start = self._pos()
        end = start + 4 + len(data) + 3
        if self.text[start:end] != f"<!--{data}-->":
            raise ValueError(f"Unexpected comment slice at {start}: {self.text[start:end]!r}")
        picker = render_lang_picker(self.lang_code, self.page_name, self.all_metas, self.meta["langPickerLabel"])
        self.edits.append((start, end, picker))
        self.picker_found = True

    def handle_starttag(self, tag, attrs):
        self._on_start(tag, attrs, self_closing=False)

    def handle_startendtag(self, tag, attrs):
        self._on_start(tag, attrs, self_closing=True)

    def _on_start(self, tag, attrs, self_closing):
        start = self._pos()
        raw = self.get_starttag_text()
        end = start + len(raw)
        attr_map = dict(attrs)
        new_attrs = list(attrs)
        tag_modified = False

        if tag == "html":
            new_attrs = self._update_html_attrs(new_attrs)
            tag_modified = True
        elif tag == "link" and attr_map.get("rel") == "canonical":
            canon = canonical_url(self.lang_code, self.page_name)
            new_attrs = _set_attr(new_attrs, "href", canon)
            alternates = [
                f'<link rel="alternate" hreflang="{m["hreflang"]}" href="{_attr_escape(canonical_url(m["code"], self.page_name))}">'
                for m in self.all_metas
            ]
            alternates.append(
                f'<link rel="alternate" hreflang="x-default" href="{_attr_escape(canonical_url("en", self.page_name))}">'
            )
            self.edits.append((start, end, _format_start_tag(tag, new_attrs, self_closing) + "\n" + "\n".join(alternates)))
            if not self_closing and tag not in VOID_TAGS:
                self.stack.append((tag, end, None))
            return
        elif tag == "meta" and attr_map.get("property") == "og:url":
            new_attrs = _set_attr(new_attrs, "content", canonical_url(self.lang_code, self.page_name))
            tag_modified = True
        elif tag == "meta" and attr_map.get("property") == "og:type":
            locale_tag = f'\n<meta property="og:locale" content="{self.meta["ogLocale"]}">'
            self.edits.append((start, end, raw + locale_tag))
            if not self_closing and tag not in VOID_TAGS:
                self.stack.append((tag, end, None))
            return

        if any(name in I18N_ATTRS for name, _ in new_attrs):
            if "data-i18n" in attr_map and "data-i18n-html" in attr_map:
                raise ValueError(f"Element <{tag}> has both data-i18n and data-i18n-html")
            if self.lang_code != "en":
                for attr_name in ("data-i18n-content", "data-i18n-alt", "data-i18n-aria-label"):
                    if attr_name in attr_map:
                        target = attr_name[len("data-i18n-"):]
                        new_attrs = _set_attr(new_attrs, target, self._require(attr_map[attr_name]))
            new_attrs = [(k, v) for k, v in new_attrs if k not in I18N_ATTRS]
            tag_modified = True

        if tag_modified:
            self.edits.append((start, end, _format_start_tag(tag, new_attrs, self_closing)))

        i18n_kind = "text" if "data-i18n" in attr_map else ("html" if "data-i18n-html" in attr_map else None)
        i18n_key = attr_map.get("data-i18n") or attr_map.get("data-i18n-html")
        if i18n_kind and any(item[2] and item[2][0] in ("text", "html") for item in self.stack):
            raise ValueError(f"Nested i18n element <{tag}> ({i18n_key})")

        ld_script = tag == "script" and attr_map.get("type") == "application/ld+json"
        if not self_closing and tag not in VOID_TAGS:
            info = None
            if i18n_kind and self.lang_code != "en":
                info = (i18n_kind, i18n_key)
            elif ld_script and self.lang_code != "en":
                info = ("ldjson", None)
            self.stack.append((tag, end, info))

    def handle_endtag(self, tag):
        end = self._pos()
        if tag == "head" and self.page_name == "index.html" and self.lang_code != "en":
            payload = {
                "locale": self.meta["dateLocale"],
                "categories": self.translation["ui"]["categories"],
                "strings": self.translation["ui"]["apps"],
                "apps": self.translation["apps"],
            }
            tag_text = f'<script id="site-i18n" type="application/json">{_safe_script_json(payload)}</script>\n'
            self.edits.append((end, end, tag_text))
        while self.stack:
            top_tag, content_start, info = self.stack.pop()
            if top_tag == tag:
                if info:
                    kind, key = info
                    if kind == "text":
                        val = html.escape(self._require(key), quote=False)
                        self.edits.append((content_start, end, val))
                    elif kind == "html":
                        self.edits.append((content_start, end, self._require(key)))
                    elif kind == "ldjson":
                        updated = self._update_ld_json(self.text[content_start:end])
                        self.edits.append((content_start, end, updated))
                break

    def _update_html_attrs(self, attrs):
        attrs = _set_attr(attrs, "lang", self.meta["htmlLang"])
        attrs = _set_attr(attrs, "data-lang", self.lang_code)
        attrs = _set_attr(attrs, "data-page", page_slug(self.page_name))
        attrs = _set_attr(attrs, "data-root", "" if self.lang_code == "en" else "../")
        return attrs

    def _update_ld_json(self, raw_json):
        doc = json.loads(raw_json)
        for node in doc.get("@graph", []):
            if node.get("@type") == "SoftwareApplication":
                node["description"] = self._require("index.ld.description")
                node["inLanguage"] = self.meta["htmlLang"]
            elif node.get("@type") == "FAQPage":
                node["inLanguage"] = self.meta["htmlLang"]
                node["mainEntity"] = [
                    {
                        "@type": "Question",
                        "name": self._require(q_key),
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": _strip_tags_plain(self._require(a_key)),
                        },
                    }
                    for q_key, a_key in INDEX_FAQ_LD_KEYS
                ]
        return "\n" + _safe_script_json(doc) + "\n"


def _set_attr(attrs, name, value):
    out = []
    replaced = False
    for k, v in attrs:
        if k == name:
            if not replaced:
                out.append((name, value))
                replaced = True
        else:
            out.append((k, v))
    if not replaced:
        out.append((name, value))
    return out


class _Pass2Parser(HTMLParser):
    """Rebases root asset/data URLs for subdirectories and appends ?v=<hash> cache-busters."""

    def __init__(self, text, lang_code, asset_hashes):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.offsets = _line_offsets(text)
        self.lang_code = lang_code
        self.asset_hashes = asset_hashes
        self.edits = []

    def _pos(self):
        line, col = self.getpos()
        return self.offsets[line - 1] + col

    def _rewrite_url(self, url):
        if not url:
            return url
        base = url
        if base in self.asset_hashes:
            base = f"{base}?v={self.asset_hashes[base]}"
        if self.lang_code != "en" and (url.startswith(ROOT_PREFIXES) or url in ROOT_FILES):
            return f"../{base}"
        return base

    def _rewrite_srcset(self, srcset):
        parts = []
        for candidate in srcset.split(","):
            stripped = candidate.lstrip()
            lead = candidate[:len(candidate) - len(stripped)]
            if not stripped:
                parts.append(candidate)
                continue
            tokens = stripped.split(None, 1)
            rewritten = self._rewrite_url(tokens[0])
            parts.append(lead + rewritten + (f" {tokens[1]}" if len(tokens) > 1 else ""))
        return ",".join(parts)

    def handle_starttag(self, tag, attrs):
        self._on_start(tag, attrs, self_closing=False)

    def handle_startendtag(self, tag, attrs):
        self._on_start(tag, attrs, self_closing=True)

    def _on_start(self, tag, attrs, self_closing):
        start = self._pos()
        raw = self.get_starttag_text()
        changed = False
        new_attrs = []
        for k, v in attrs:
            if v is not None and k in ("href", "src", "data-src", "poster"):
                nv = self._rewrite_url(v)
                if nv != v:
                    changed = True
                new_attrs.append((k, nv))
            elif v is not None and k == "srcset":
                nv = self._rewrite_srcset(v)
                if nv != v:
                    changed = True
                new_attrs.append((k, nv))
            else:
                new_attrs.append((k, v))
        if changed:
            self.edits.append((start, start + len(raw), _format_start_tag(tag, new_attrs, self_closing)))


def render_page(source_html, page_name, lang_code, translation, all_metas, asset_hashes):
    """Renders one localized HTML page from an English source template."""
    meta = next(m for m in all_metas if m["code"] == lang_code)
    p1 = _Pass1Parser(source_html, page_name, lang_code, meta, translation, all_metas)
    p1.feed(source_html)
    p1.close()
    if not p1.picker_found:
        raise ValueError(f"{page_name}: missing <!-- lang-picker -->")
    pass1_html = _apply_edits(source_html, p1.edits)

    p2 = _Pass2Parser(pass1_html, lang_code, asset_hashes)
    p2.feed(pass1_html)
    p2.close()
    return _apply_edits(pass1_html, p2.edits)


def build_sitemap(all_metas):
    """Builds sitemap.xml covering every page in every language, with hreflang alternate links."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">',
    ]
    for page_name in PAGES:
        en_href = xml_escape(canonical_url("en", page_name), {'"': "&quot;"})
        alternates = [
            f'    <xhtml:link rel="alternate" hreflang="{m["hreflang"]}" href="{xml_escape(canonical_url(m["code"], page_name), {"\"": "&quot;"})}"/>'
            for m in all_metas
        ]
        alternates.append(f'    <xhtml:link rel="alternate" hreflang="x-default" href="{en_href}"/>')
        for meta in all_metas:
            loc = xml_escape(canonical_url(meta["code"], page_name))
            lines.append("  <url>")
            lines.append(f"    <loc>{loc}</loc>")
            lines.extend(alternates)
            lines.append("  </url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"
