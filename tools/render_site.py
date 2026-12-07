#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Writes the published site: static localized pages for all supported languages,
assets, sitemap.xml, and catalog.json (the file both the phone app and the landing page read)."""

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i18n_site  # noqa: E402

HOOKS = ('id="app-grid"', 'id="manager-release"', 'id="catalog-generated"', 'src="apps.js"', 'src="lang.js"')


def render(catalog, site, output, icons=None, i18n=None):
    site = Path(site)
    output = Path(output)
    page = (site / "index.html").read_text(encoding="utf-8")
    for hook in HOOKS:
        if hook not in page:
            raise SystemExit(f"index.html has no {hook}")
    if not isinstance(catalog.get("apps"), list):
        raise SystemExit("catalog has no apps")
    if i18n is None:
        candidate = site.parent / "i18n"
        i18n = candidate if candidate.is_dir() else Path(__file__).resolve().parents[1] / "i18n"
    translations = i18n_site.load_translations(i18n)
    all_metas = i18n_site.build_metas(translations)

    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(site, output, ignore=shutil.ignore_patterns("*.license", "sitemap.xml"))
    if icons and Path(icons).is_dir():
        shutil.copytree(icons, output / "icons", dirs_exist_ok=True)

    # Pages lets browsers keep a file 10 minutes: a page names these with their hash, so a reload
    # after a deploy never runs a new page with an old script or stylesheet.
    asset_hashes = {
        name: hashlib.sha256((output / name).read_bytes()).hexdigest()[:12]
        for name in i18n_site.VERSIONED_FILES
    }

    for page_name in i18n_site.PAGES:
        source_html = (site / page_name).read_text(encoding="utf-8")
        for meta in all_metas:
            code = meta["code"]
            rendered = i18n_site.render_page(
                source_html,
                page_name,
                code,
                translations.get(code),
                all_metas,
                asset_hashes,
            )
            target = output / page_name if code == "en" else output / code / page_name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(rendered, encoding="utf-8")

    (output / "sitemap.xml").write_text(i18n_site.build_sitemap(all_metas), encoding="utf-8")
    (output / "catalog.json").write_text(json.dumps(catalog, separators=(",", ":")) + "\n", encoding="ascii")
    (output / ".nojekyll").write_text("")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--site", default="site", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    render(json.loads(args.catalog.read_text(encoding="utf-8")), args.site, args.output, args.catalog.parent / "icons")


if __name__ == "__main__":
    main()
