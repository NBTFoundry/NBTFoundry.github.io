# SPDX-License-Identifier: MPL-2.0
import sys
import unittest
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
