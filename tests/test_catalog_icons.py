# SPDX-License-Identifier: MPL-2.0
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("catalog_icons", Path(__file__).resolve().parents[1] / "tools/catalog_icons.py")
icons = importlib.util.module_from_spec(spec)
spec.loader.exec_module(icons)


class CatalogIconsTest(unittest.TestCase):
    community_entry = {"id": "clock", "repo": "NBTFoundry/community-apps", "iconSource": "release/icon.png"}
    community_release = {"tag_name": "clock-v1.2.3"}

    def test_exact_release_ref_and_content_addressed_copy(self):
        data = icons.HEADER + bytes(40)
        seen = []
        def request(url, token, accept):
            seen.append(url)
            self.assertIsNone(token)
            return io.BytesIO(data)
        with tempfile.TemporaryDirectory() as folder:
            record = icons.copy({"id": "gauges", "repo": "NBTFoundry/nf-gauges", "iconSource": "release/icon.png"},
                                {"tag_name": "v0.9.0"}, folder, request)
            digest = hashlib.sha256(data).hexdigest()
            self.assertEqual(record, {"icon": f"icons/gauges-{digest}.png", "iconSha256": digest})
            self.assertEqual(Path(folder, f"gauges-{digest}.png").read_bytes(), data)
            self.assertEqual(seen, ["https://raw.githubusercontent.com/NBTFoundry/nf-gauges/v0.9.0/release/icon.png"])

    def test_bad_path_size_and_dimensions(self):
        for path in ("../icon.png", "release/../icon.png", "release/icons/../icon.png",
                     "release/other/icon.png", "release/icons/nested/icon.png", "https://evil/icon.png"):
            self.assertIsNone(icons.SOURCE.fullmatch(path))
        with tempfile.TemporaryDirectory() as folder:
            for data in (bytes(100), icons.HEADER + bytes(icons.MAX)):
                with self.assertRaises(ValueError):
                    icons.copy({"id": "test", "repo": "org/app", "iconSource": "release/icon.png"},
                               {"tag_name": "v1.0.0"}, folder, lambda *args: io.BytesIO(data))

    def test_community_icon_comes_from_the_reviewed_source_commit(self):
        source = {"repository": "someone/nf-clock", "commit": "a" * 40, "version": "1.2.3"}
        data = icons.HEADER + bytes(40)
        seen = []

        def request(url, token, accept):
            seen.append(url)
            self.assertIsNone(token)
            return io.BytesIO(json.dumps(source).encode() if accept == "application/json" else data)

        with tempfile.TemporaryDirectory() as folder:
            entry = {**self.community_entry, "iconSource": "release/icons/clock.png"}
            record = icons.copy(entry, self.community_release, folder, request)
            digest = hashlib.sha256(data).hexdigest()
            self.assertEqual(record["iconSha256"], digest)
            self.assertEqual(Path(folder, f"clock-{digest}.png").read_bytes(), data)
        self.assertEqual(seen, [
            "https://raw.githubusercontent.com/NBTFoundry/community-apps/clock-v1.2.3/apps/clock.json",
            "https://raw.githubusercontent.com/someone/nf-clock/" + "a" * 40 + "/release/icons/clock.png",
        ])

    def test_community_source_is_bounded_and_matches_the_release(self):
        good = {"repository": "someone/nf-clock", "commit": "a" * 40, "version": "1.2.3"}
        bad = [b"x" * 8193, b"not json", b"[]"]
        for changes in ({"repository": "https://evil/repo"}, {"repository": "someone/repo/../other"},
                        {"repository": None}, {"commit": "main"}, {"commit": None}, {"version": "1.2.4"}):
            bad.append(json.dumps({**good, **changes}).encode())
        with tempfile.TemporaryDirectory() as folder:
            for data in bad:
                seen = []

                def request(url, *args):
                    seen.append(url)
                    return io.BytesIO(data)

                with self.subTest(data=data[:120]), self.assertRaises(ValueError):
                    icons.copy(self.community_entry, self.community_release, folder, request)
                self.assertEqual(len(seen), 1)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_missing_community_artwork_keeps_the_fallback(self):
        source = {"repository": "someone/nf-clock", "commit": "a" * 40, "version": "1.2.3"}

        def request(url, token, accept):
            if accept == "application/json":
                return io.BytesIO(json.dumps(source).encode())
            raise icons.urllib.error.HTTPError(url, 404, "not found", {}, None)

        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(icons.copy(self.community_entry, self.community_release, folder, request))
