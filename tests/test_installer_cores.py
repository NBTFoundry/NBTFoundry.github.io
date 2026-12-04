# SPDX-License-Identifier: MPL-2.0
import sys
import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import installer_cores
class InstallerCores(unittest.TestCase):
    def test_retains_stable_and_newer_betas_for_each_host(self):
        rows = [dict(host=h, sequence=n, prerelease=b) for h,n,b in
                [(1,6001,False),(1,6002,True),(1,6000,True),(2,7000,False),(2,7001,True)]]
        kept = installer_cores.retain(rows)
        self.assertEqual([(r["host"],r["sequence"]) for r in kept], [(2,7001),(2,7000),(1,6002),(1,6001)])
    def test_no_core_config_is_optional(self):
        self.assertEqual(installer_cores.catalog(None, None, '.', None, None, print), [])
    def test_rejects_unreviewed_repository(self):
        with self.assertRaises(ValueError):
            installer_cores.catalog({"repo":"elsewhere/installer"}, None, '.', None, None, print)

    def test_retains_and_reverifies_old_host_beyond_release_window(self):
        old = dict(version="0.1.0", sequence=1000, host=1, prerelease=False, size=1000, sha256="a"*64,
                   url="https://github.com/NBTFoundry/installer/releases/download/v0.1.0/nbt-installer-core-0.1.0.nbtc")
        releases = [dict(tag_name=f"v0.2.{i}", prerelease=False, assets=[dict(id=i, state="uploaded",
            name=f"nbt-installer-core-0.2.{i}.nbtc", size=1000,
            browser_download_url=f"https://github.com/NBTFoundry/installer/releases/download/v0.2.{i}/nbt-installer-core-0.2.{i}.nbtc")]) for i in range(65,0,-1)]
        downloaded = []
        def download(asset, target):
            downloaded.append(asset["browser_download_url"])
            return "a"*64
        def verify(path, public):
            if "retained" in path.name:
                return {"version":"0.1.0", "sequence":1000, "host":1}
            i = int(path.stem.removeprefix("core-"))
            return {"version":f"0.2.{i}", "sequence":2000+i, "host":2}
        with tempfile.TemporaryDirectory() as work, patch.object(installer_cores.core_files, "read_core", side_effect=verify) as reader:
            records = installer_cores.catalog({"repo":"NBTFoundry/installer"}, None, work,
                lambda *_: releases, download, lambda _: None, [old])
        self.assertIn(old, records)
        self.assertEqual(len(downloaded),65)
        self.assertEqual(reader.call_count,65)

    def test_bounds_catalog_without_evicting_older_interfaces(self):
        old = dict(host=1, sequence=1000, prerelease=False)
        beta_only = dict(host=3, sequence=999, prerelease=True)
        recent = [dict(host=2, sequence=2000+i, prerelease=True) for i in range(80)]
        kept = installer_cores.retain([old, beta_only, *recent])
        self.assertEqual(len(kept),64)
        self.assertIn(old,kept)
        self.assertIn(beta_only,kept)
