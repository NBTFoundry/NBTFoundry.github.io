# SPDX-License-Identifier: MPL-2.0
import hashlib
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("catalog_icons", Path(__file__).resolve().parents[1] / "tools/catalog_icons.py")
icons = importlib.util.module_from_spec(spec)
spec.loader.exec_module(icons)


class CatalogIconsTest(unittest.TestCase):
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
        for path in ("../icon.png", "release/../icon.png", "https://evil/icon.png"):
            self.assertIsNone(icons.SOURCE.fullmatch(path))
        with tempfile.TemporaryDirectory() as folder:
            for data in (bytes(100), icons.HEADER + bytes(icons.MAX)):
                with self.assertRaises(ValueError):
                    icons.copy({"id": "test", "repo": "org/app", "iconSource": "release/icon.png"},
                               {"tag_name": "v1.0.0"}, folder, lambda *args: io.BytesIO(data))
