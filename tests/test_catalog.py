# SPDX-License-Identifier: MPL-2.0
"""The verifier and the catalog builder, against files signed here with throwaway keys."""

import base64
import hashlib
import io
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_catalog  # noqa: E402
import catalog_icons  # noqa: E402
import nbt_files  # noqa: E402
import play_build  # noqa: E402
import render_site  # noqa: E402
import testflight_build  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def make_key(folder, name):
    private = Path(folder, f"{name}.key")
    subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072",
                    "-out", str(private)], check=True, capture_output=True)
    subprocess.run(["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(Path(folder, f"{name}-public.pem"))],
                   check=True, capture_output=True)
    return private


def sign(key, data):
    return subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)], input=data,
                          capture_output=True, check=True).stdout


def package(key, app="doom", version="1.0.2", sequence=1000002, payload=b"\x7fELF" + b"\0" * 60, extra="",
            uses="show", optional="", stored=None, platform="qnx6.5-armv7le"):
    """NBTMGR1, or NBTMGR2 with `stored` as its (zstd) payload: only its digest is checked here."""
    kept = payload if stored is None else stored
    manifest = (f"app={app}\npackage={'ab' * 16}\nversion={version}\nsequence={sequence}\n"
                f"platform={platform}\ncompat=nbt_6.5_armv7\nsize={len(payload)}\n"
                f"sha256={hashlib.sha256(payload).hexdigest()}\n"
                + ("" if stored is None else
                   f"stored_size={len(stored)}\nstored_sha256={hashlib.sha256(stored).hexdigest()}\n")
                + f"bridge=1.7\nbridge-uses={uses}\nbridge-optional={optional}\n{extra}").encode()
    magic = b"NBTMGR1\n" if stored is None else b"NBTMGR2\n"
    header = struct.pack(">8sIIQ", magic, len(manifest), 384, len(kept))
    return header + manifest + sign(key, header + manifest) + kept


def release(key, version="0.3.1", sequence=3001, compressed=False, platform="qnx6.5-armv7le"):
    """NBTRLS3, or NBTRLS4: each component stored as other bytes (its zstd frame), one signed digest."""
    components = [(name, bytes([i]) * (i + 1)) for i, name in enumerate(nbt_files.COMPONENTS_V1)]
    components.append(("runner", b"runner"))
    stored = [b"z" + d for _, d in components] if compressed else [d for _, d in components]
    manifest = f"version={version}\nsequence={sequence}\nplatform={platform}\ncompat=nbt-evo-dev\n"
    if compressed:
        manifest += f"stored_sha256={hashlib.sha256(b''.join(stored)).hexdigest()}\n"
    manifest += "".join(f"{n}_size={len(d)}\n{n}_sha256={hashlib.sha256(d).hexdigest()}\n"
                        + (f"{n}_stored_size={len(z)}\n" if compressed else "")
                        for (n, d), z in zip(components, stored))
    header = struct.pack(">8sII", b"NBTRLS4\n" if compressed else b"NBTRLS3\n", len(manifest), 384)
    return header + manifest.encode() + sign(key, header + manifest.encode()) + b"".join(stored)


def patch(key, app="doom", version="1.0.2", base=b"installed", assets="none", stored=b"segments", extra=""):
    """NBTDLT1; `base` None: the whole release compressed. Only its signed lines and digest are checked here."""
    base_size, base = (0, b"") if base is None else (len(base), base)
    manifest = (f"app={app}\nversion={version}\nbase_size={base_size}\nbase_sha256={hashlib.sha256(base).hexdigest()}\n"
                f"size=64\nsha256={'0' * 64}\nhead_size=0\nsegments_size={len(stored)}\nassets={assets}\n"
                + (f"assets_tree={'1' * 64}\n" if assets == "kept" else "")
                + f"stored_size={len(stored)}\nstored_sha256={hashlib.sha256(stored).hexdigest()}\n{extra}").encode()
    header = struct.pack(">8sII", b"NBTDLT1\n", len(manifest), 384)
    return header + manifest + sign(key, header + manifest) + stored


class Keys:
    folder = None

    @classmethod
    def get(cls):
        if cls.folder is None:
            cls.folder = tempfile.mkdtemp()
            cls.apps = make_key(cls.folder, "apps")
            cls.manager = make_key(cls.folder, "manager")
            cls.other = make_key(cls.folder, "other")
        return cls


class VerifierTest(unittest.TestCase):
    def setUp(self):
        self.keys = Keys.get()
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)

    def write(self, data):
        path = Path(self.work.name, "file")
        path.write_bytes(data)
        return path

    def test_package(self):
        info = nbt_files.read_package(self.write(package(self.keys.apps, extra="property=Licence|GPL\ntext=Hello\n")),
                                      Path(self.keys.folder, "apps-public.pem"))
        self.assertEqual((info["app"], info["version"], info["sequence"], info["bridge"]), ("doom", "1.0.2", "1000002", "1.7"))
        self.assertEqual(info["properties"], [{"label": "Licence", "value": "GPL"}])
        self.assertEqual(info["text"], ["Hello"])
        self.assertEqual(info["uses"], ["show"])
        info = nbt_files.read_package(self.write(package(self.keys.apps, uses="show,files", optional="gamepad,files")),
                                      Path(self.keys.folder, "apps-public.pem"))
        self.assertEqual(info["uses"], ["show", "files", "gamepad"])
        info = nbt_files.read_package(self.write(package(self.keys.apps, uses="Show")),
                                      Path(self.keys.folder, "apps-public.pem"))
        self.assertEqual(info["uses"], [])

    def test_package_refusals(self):
        public = Path(self.keys.folder, "apps-public.pem")
        good = package(self.keys.apps)
        for data, reason in ((package(self.keys.other), "bad signature"),
                             (good[:-1] + b"X", "payload digest"),
                             (good[:-1], "header"),
                             (package(self.keys.apps, app="manager"), "manifest")):
            with self.assertRaises(nbt_files.Invalid) as caught:
                nbt_files.read_package(self.write(data), public)
            self.assertEqual(str(caught.exception), reason)

    def test_release(self):
        public = Path(self.keys.folder, "manager-public.pem")
        info = nbt_files.read_release(self.write(release(self.keys.manager)), public)
        self.assertEqual((info["version"], info["sequence"], info["format"]), ("0.3.1", "3001", "NBTRLS3"))
        self.assertEqual(info["platform"], "qnx6.5-armv7le")
        with self.assertRaises(nbt_files.Invalid):
            nbt_files.read_release(self.write(release(self.keys.manager)[:-1] + b"X"), public)
        with self.assertRaises(nbt_files.Invalid):
            nbt_files.read_release(self.write(release(self.keys.apps)), public)

    def test_platforms(self):
        """Both head units' files are read, with their platform; any other platform is refused."""
        apps, manager = Path(self.keys.folder, "apps-public.pem"), Path(self.keys.folder, "manager-public.pem")
        x86 = "qnx6.5-x86"
        self.assertEqual(nbt_files.read_release(self.write(release(self.keys.manager, platform=x86)), manager)["platform"], x86)
        self.assertEqual(nbt_files.read_package(self.write(package(self.keys.apps, platform=x86)), apps)["platform"], x86)
        self.assertEqual(nbt_files.read_package(self.write(package(self.keys.apps)), apps)["platform"], "qnx6.5-armv7le")
        self.assertEqual(set(nbt_files.PLATFORMS), set(build_catalog.PLATFORMS))
        for other in ("qnx6.6-armv7le", "linux-x86"):
            with self.assertRaises(nbt_files.Invalid):
                nbt_files.read_release(self.write(release(self.keys.manager, platform=other)), manager)
            with self.assertRaises(nbt_files.Invalid):
                nbt_files.read_package(self.write(package(self.keys.apps, platform=other)), apps)

    def test_compressed(self):
        """NBTMGR2 and NBTRLS4: their stored bytes checked against the signed digest."""
        apps, manager = Path(self.keys.folder, "apps-public.pem"), Path(self.keys.folder, "manager-public.pem")
        packed = package(self.keys.apps, stored=b"zstd frame")
        self.assertEqual(nbt_files.read_package(self.write(packed), apps)["format"], "NBTMGR2")
        self.assertEqual(nbt_files.read_package(self.write(package(self.keys.apps)), apps)["format"], "NBTMGR1")
        for data, reason in ((packed[:-1] + b"X", "payload digest"), (packed + b"X", "header"),
                             (b"NBTMGR3\n" + packed[8:], "header")):
            with self.assertRaises(nbt_files.Invalid) as caught:
                nbt_files.read_package(self.write(data), apps)
            self.assertEqual(str(caught.exception), reason)
        info = nbt_files.read_release(self.write(release(self.keys.manager, compressed=True)), manager)
        self.assertEqual(info["format"], "NBTRLS4")
        with self.assertRaises(nbt_files.Invalid):
            nbt_files.read_release(self.write(release(self.keys.manager, compressed=True)[:-1] + b"X"), manager)

    def test_patch(self):
        apps, manager = Path(self.keys.folder, "apps-public.pem"), Path(self.keys.folder, "manager-public.pem")
        good = patch(self.keys.apps)
        self.assertFalse(nbt_files.read_patch(self.write(good), apps, "doom", "1.0.2"))
        self.assertFalse(nbt_files.read_patch(self.write(patch(self.keys.apps, assets="kept")), apps, "doom", "1.0.2"))
        whole = patch(self.keys.manager, app="manager", version="0.3.1", base=None)
        self.assertTrue(nbt_files.read_patch(self.write(whole), manager, "manager", "0.3.1"))
        for data, reason in ((good[:-1] + b"X", "payload digest"), (good + b"X", "manifest"), (good[:20], "truncated"),
                             (patch(self.keys.other), "bad signature"), (package(self.keys.apps), "header"),
                             (patch(self.keys.apps, assets="some"), "manifest"),
                             (patch(self.keys.apps, extra="more=1\n"), "manifest"),
                             (patch(self.keys.apps, base=None), "manifest"),  # whole: NBT Manager's only
                             (patch(self.keys.apps, version="1.0.3"), "gives doom 1.0.3, not doom 1.0.2")):
            with self.assertRaises(nbt_files.Invalid) as caught:
                nbt_files.read_patch(self.write(data), apps, "doom", "1.0.2")
            self.assertEqual(str(caught.exception), reason)


class FakeGitHub:
    """GitHub releases whose assets are files signed here; counts downloads."""

    def __init__(self, folder):
        self.folder, self.by_repo, self.downloads, self.next_id = folder, {}, [], 100

    def add(self, repo, tag, data, prerelease=False, name=None, more=()):
        """A release with one file, `data`, and `more`: (name, data) of its other files."""
        assets = []
        for asset_name, asset_data in ((name or f"x-{tag[1:]}.nbt", data), *more):
            self.next_id += 1
            path = Path(self.folder, f"asset{self.next_id}")
            path.write_bytes(asset_data)
            assets.append({"id": self.next_id, "name": asset_name, "state": "uploaded", "size": len(asset_data),
                           "digest": "sha256:" + hashlib.sha256(asset_data).hexdigest(),
                           "updated_at": "2026-11-01T00:00:00Z",
                           "browser_download_url": f"https://example/{self.next_id}", "path": path})
        self.by_repo.setdefault(repo, []).append({"tag_name": tag, "prerelease": prerelease, "draft": False,
                                                   "published_at": "2026-11-01T00:00:00Z",
                                                   "html_url": f"https://example/{tag}", "assets": assets})

    def releases(self, repo, token, app=None):
        found = [r for r in self.by_repo.get(repo, []) if build_catalog.tag_version(r["tag_name"], app)]
        return sorted(found, key=lambda r: build_catalog.tag_version(r["tag_name"], app), reverse=True)

    def download(self, asset, target):
        self.downloads.append(asset["id"])
        data = asset["path"].read_bytes()
        target.write_bytes(data)
        return hashlib.sha256(data).hexdigest()


class ReleaseListTest(unittest.TestCase):
    """build_catalog.releases against GitHub's answers."""

    def answers(self, listed, tags, by_tag):
        def fake(url, token, accept=None):
            path = url[len(build_catalog.API):]
            if path == "/repos/o/r/releases?per_page=100":
                return io.BytesIO(json.dumps(listed).encode())
            if path == "/repos/o/r/tags?per_page=100":
                return io.BytesIO(json.dumps([{"name": t} for t in tags]).encode())
            name = path.rpartition("/")[2]
            if path.startswith("/repos/o/r/releases/tags/") and name in by_tag:
                return io.BytesIO(json.dumps(by_tag[name]).encode())
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return mock.patch.object(build_catalog, "request", side_effect=fake)

    def test_tags_newer_than_the_list_are_looked_up(self):
        listed = [{"tag_name": "v0.19.3", "draft": False}, {"tag_name": "v0.19.2", "draft": False}]
        by_tag = {"v0.20.1": {"tag_name": "v0.20.1", "draft": False},
                  "v0.20.0": {"tag_name": "v0.20.0", "draft": False},
                  "v0.19.1": {"tag_name": "v0.19.1", "draft": False}}
        # v0.21.0: a tag whose release is not published yet; v0.19.1 is older than the list.
        with self.answers(listed, ["v0.21.0", "v0.20.1", "v0.20.0", "v0.19.3", "v0.19.1", "other"], by_tag) as fake:
            found = build_catalog.releases("o/r", "token")
        self.assertEqual([r["tag_name"] for r in found], ["v0.20.1", "v0.20.0", "v0.19.3", "v0.19.2"])
        looked_up = [c.args[0].rpartition("/")[2] for c in fake.call_args_list if "/releases/tags/" in c.args[0]]
        self.assertEqual(looked_up, ["v0.21.0", "v0.20.1", "v0.20.0"])

    def test_a_listed_release_is_not_looked_up_again(self):
        listed = [{"tag_name": "v1.0.0", "draft": False}, {"tag_name": "v1.1.0", "draft": True}]
        with self.answers(listed, ["v1.0.0"], {}) as fake:
            self.assertEqual([r["tag_name"] for r in build_catalog.releases("o/r", None)], ["v1.0.0"])
        self.assertEqual(fake.call_count, 2)


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.keys = Keys.get()
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = work.name
        self.github = FakeGitHub(self.folder)
        for name in ("releases", "download"):
            original = getattr(build_catalog, name)
            setattr(build_catalog, name, getattr(self.github, name))
            self.addCleanup(setattr, build_catalog, name, original)
        self.apps = Path(self.folder, "apps.json")
        self.allow([{"id": "doom", "repo": "NBTFoundry/nf-doom"}])

    def allow(self, entries, **extra):
        base = {"name": "Doom", "summary": "A game.", "license": "GPL", "category": "game"}
        self.apps.write_text(json.dumps({"apps": [{**base, **e, **extra} for e in entries]}))

    def build(self, previous=None):
        return build_catalog.build(self.apps, self.keys.folder, None, previous, log=lambda _: None)

    def versions(self, catalog):
        return [(r["version"], r["prerelease"]) for r in catalog["apps"][0]["releases"]]

    def test_tags_of_a_repository_with_several_applications(self):
        self.assertEqual(build_catalog.tag_version("clock-v1.2.3", "clock"), (1, 2, 3))
        self.assertEqual(build_catalog.tag_version("v1.2.3", "clock"), (1, 2, 3))
        self.assertIsNone(build_catalog.tag_version("clock2-v1.2.3", "clock"))
        self.assertIsNone(build_catalog.tag_version("clock-v1.2", "clock"))
        self.assertIsNone(build_catalog.tag_version("doom-v1.0.0", None))

    def test_release_notes(self):
        body = ("<!-- a comment -->\r\n### New\r\n\r\n- **Settings \u203a Theme** takes `the make`.\n"
                "* See [the page](https://example/x).\n- bad\x07line\n\n---\n\nSigned with the key; built from abc.\n")
        self.assertEqual(build_catalog.release_notes(body),
                         ["### New", "- Settings \u203a Theme takes the make.", "- See the page."])
        self.assertEqual(build_catalog.release_notes("Signed with the key; built from abc.\n"), [])
        self.assertEqual(build_catalog.release_notes(None), [])
        long = build_catalog.release_notes("\n".join("- " + "x" * 400 for _ in range(40)) + "\n---\n")
        self.assertEqual((len(long), len(long[0])), (build_catalog.NOTES_LINES, build_catalog.NOTES_LINE))

    def test_notes_follow_the_release_page_even_from_the_previous_catalog(self):
        self.github.add("NBTFoundry/nf-doom", "v1.0.2", package(self.keys.apps))
        first = self.build()
        self.assertEqual(first["apps"][0]["releases"][0]["notes"], [])
        self.github.by_repo["NBTFoundry/nf-doom"][0]["body"] = "### Fixed\n\n- Sound.\n\n---\n\nSigned.\n"
        second = self.build(first)
        self.assertEqual(second["apps"][0]["releases"][0]["notes"], ["### Fixed", "- Sound."])
        self.assertEqual(len(self.github.downloads), 1)

    def test_stable_and_newer_beta(self):
        self.github.add("NBTFoundry/nf-doom", "v1.0.1", package(self.keys.apps, version="1.0.1", sequence=1000001))
        self.github.add("NBTFoundry/nf-doom", "v1.0.2", package(self.keys.apps))
        self.github.add("NBTFoundry/nf-doom", "v1.1.0", package(self.keys.apps, version="1.1.0", sequence=1001000), True)
        self.assertEqual(self.versions(self.build()), [("1.1.0", True), ("1.0.2", False), ("1.0.1", False)])

    def test_older_releases_for_going_back(self):
        # Betas before the newest stable release are left out; betas alone are all listed.
        self.github.add("NBTFoundry/nf-doom", "v0.9.0", package(self.keys.apps, version="0.9.0", sequence=900000), True)
        self.github.add("NBTFoundry/nf-doom", "v1.0.0", package(self.keys.apps, version="1.0.0", sequence=1000000))
        self.github.add("NBTFoundry/nf-doom", "v1.0.1", package(self.keys.apps, version="1.0.1", sequence=1000001), True)
        self.github.add("NBTFoundry/nf-doom", "v1.0.2", package(self.keys.apps), True)
        self.assertEqual(self.versions(self.build()), [("1.0.2", True), ("1.0.1", True), ("1.0.0", False)])
        for minor in range(1, 9):
            self.github.add("NBTFoundry/nf-doom", f"v1.{minor}.0",
                            package(self.keys.apps, version=f"1.{minor}.0", sequence=1000000 + 1000 * minor))
        listed = self.versions(self.build())
        self.assertEqual(len(listed), build_catalog.KEEP)
        self.assertEqual(listed[0], ("1.8.0", False))

    def test_newest_stable_kept_behind_many_betas(self):
        # A phone without betas still finds the newest stable release.
        self.github.add("NBTFoundry/nf-doom", "v0.9.0", package(self.keys.apps, version="0.9.0", sequence=900000))
        self.github.add("NBTFoundry/nf-doom", "v1.0.0", package(self.keys.apps, version="1.0.0", sequence=1000000))
        for patch in range(1, 9):
            self.github.add("NBTFoundry/nf-doom", f"v1.0.{patch}",
                            package(self.keys.apps, version=f"1.0.{patch}", sequence=1000000 + patch), True)
        listed = self.versions(self.build())
        self.assertEqual(len(listed), build_catalog.KEEP)
        self.assertEqual(listed[0], ("1.0.8", True))
        self.assertEqual(listed[-2:], [("1.0.4", True), ("1.0.0", False)])
        # Betas alone: the newest KEEP.
        self.allow([{"id": "doom", "repo": "NBTFoundry/nf-doom"}], withdrawn=["1.0.0", "0.9.0"])
        self.assertEqual(self.versions(self.build())[-1], ("1.0.3", True))

    def test_capabilities_listed(self):
        self.github.add("NBTFoundry/nf-doom", "v1.0.2", package(self.keys.apps, uses="show,files"))
        first = self.build()
        self.assertEqual(first["apps"][0]["releases"][0]["uses"], ["show", "files"])
        # A record from a catalog before the field is read again.
        del first["apps"][0]["releases"][0]["uses"]
        self.assertEqual(self.build(first)["apps"][0]["releases"][0]["uses"], ["show", "files"])
        self.assertEqual(len(self.github.downloads), 2)

    def test_bad_newest_falls_back_and_withdrawn_skipped(self):
        self.github.add("NBTFoundry/nf-doom", "v1.0.1", package(self.keys.apps, version="1.0.1", sequence=1000001))
        self.github.add("NBTFoundry/nf-doom", "v1.0.2", package(self.keys.apps))
        self.github.add("NBTFoundry/nf-doom", "v1.0.3", package(self.keys.other, version="1.0.3", sequence=1000003))
        self.assertEqual(self.versions(self.build()), [("1.0.2", False), ("1.0.1", False)])
        self.allow([{"id": "doom", "repo": "NBTFoundry/nf-doom"}], withdrawn=["1.0.2"])
        self.assertEqual(self.versions(self.build()), [("1.0.1", False)])

    def test_other_app_id_refused(self):
        self.github.add("NBTFoundry/nf-doom", "v1.0.2", package(self.keys.apps, app="snes9x"))
        self.assertEqual(self.versions(self.build()), [])

    def test_previous_catalog_skips_downloads(self):
        self.github.add("NBTFoundry/nf-doom", "v1.0.2", package(self.keys.apps))
        first = self.build()
        self.assertEqual(len(self.github.downloads), 1)
        second = self.build(json.loads(json.dumps(first)))
        self.assertEqual(len(self.github.downloads), 1)
        self.assertEqual(second["apps"], first["apps"])

    def community(self, sources):
        """A community application, `clock`, whose apps/clock.json at each tag is `sources[tag]`."""
        self.allow([{"id": "clock", "repo": "NBTFoundry/community-apps", "iconSource": "release/icon.png"}])
        for tag in sources:
            version = tag.partition("-v")[2]
            self.github.add("NBTFoundry/community-apps", tag, package(
                self.keys.apps, app="clock", version=version, sequence=int(version.replace(".", "")) + 1000000))
        seen = []

        def request(url, token, accept=None):
            seen.append(url)
            prefix = "https://raw.githubusercontent.com/NBTFoundry/community-apps/"
            tag = url[len(prefix):].partition("/")[0] if url.startswith(prefix) else None
            if tag in sources and url.endswith("/apps/clock.json"):
                return io.BytesIO(json.dumps(sources[tag]).encode())
            if url.endswith("/release/icon.png"):
                return io.BytesIO(catalog_icons.HEADER + bytes(40))
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        patch = mock.patch.object(build_catalog, "request", side_effect=request)
        patch.start()
        self.addCleanup(patch.stop)
        return seen

    def test_community_source_names_the_developer(self):
        pinned = {"commit": "a" * 40}
        seen = self.community({
            "clock-v1.0.0": {**pinned, "repository": "someone/old-clock", "version": "1.0.0"},
            "clock-v1.1.0": {**pinned, "repository": "someone/nf-clock", "version": "1.1.0"},
        })
        with tempfile.TemporaryDirectory() as icons:
            app = build_catalog.build(self.apps, self.keys.folder, None, log=lambda _: None, icons=Path(icons))["apps"][0]
        # The newest listed release's repository, read once per release for the icon too.
        self.assertEqual(app["source"], "someone/nf-clock")
        self.assertTrue(app["icon"].startswith("icons/clock-"))
        self.assertEqual(sum(url.endswith("/apps/clock.json") for url in seen), 2)
        self.assertIn("https://raw.githubusercontent.com/someone/nf-clock/" + "a" * 40 + "/release/icon.png", seen)
        self.assertNotIn("source", app["releases"][0])
        # An application of its own repository has none: its `repo` is its source.
        self.allow([{"id": "doom", "repo": "NBTFoundry/nf-doom"}])
        self.assertNotIn("source", self.build()["apps"][0])

    def test_community_source_unavailable(self):
        self.community({"clock-v1.0.0": {"repository": "someone/nf-clock", "commit": "a" * 40, "version": "1.0.1"}})
        said = []
        with tempfile.TemporaryDirectory() as icons:
            app = build_catalog.build(self.apps, self.keys.folder, None, log=said.append, icons=Path(icons))["apps"][0]
        # Listed all the same, without its developer or artwork.
        self.assertEqual(self.versions({"apps": [app]}), [("1.0.0", False)])
        self.assertNotIn("source", app)
        self.assertIsNone(app["icon"])
        self.assertTrue(any("source unavailable" in line for line in said), said)

    def test_manager_release(self):
        self.allow([{"id": "manager", "repo": "NBTFoundry/manager"}])
        self.github.add("NBTFoundry/manager", "v0.3.1", release(self.keys.manager), True, name="nbt-manager-0.3.1.nbtr")
        files = self.build()["apps"][0]["releases"][0]["files"]
        self.assertEqual([(f["name"], f["version"], f["format"]) for f in files],
                         [("nbt-manager-0.3.1.nbtr", "0.3.1", "NBTRLS3")])

    X86 = "qnx6.5-x86"
    ENTRYNAV2 = "linux3.12-armv7hf"

    def original_nbt(self, **settings):
        """NBT Manager listed for the original NBT too; 0.49.0 for both head units, 0.48.0 NBT Evo only."""
        self.allow([{"id": "manager", "repo": "NBTFoundry/manager", "platforms": {self.X86: settings}}])
        self.github.add("NBTFoundry/manager", "v0.48.0", release(self.keys.manager, "0.48.0", 48000),
                        name="nbt-manager-0.48.0.nbtr")
        self.github.add("NBTFoundry/manager", "v0.49.0", release(self.keys.manager, "0.49.0", 49000), True,
                        name="nbt-manager-0.49.0.nbtr",
                        more=[("nbt-manager-0.49.0-x86.nbtr", release(self.keys.manager, "0.49.0", 49000, platform=self.X86))])

    def files(self, app):
        return [[(f["name"], f["version"]) for f in r["files"]] for r in app["releases"]]

    def test_patches_of_the_releases_a_phone_offers(self):
        """The newest release's and the newest stable one's, newest version first, each downloaded once."""
        def release_with(tag, sequence, prerelease, bases):
            version = tag[1:]
            self.github.add("NBTFoundry/nf-doom", tag, package(self.keys.apps, version=version, sequence=sequence),
                            prerelease, name=f"doom-{version}.nbt",
                            more=[(f"doom-{version}-from-{base}.nbtd", patch(self.keys.apps, version=version, base=base.encode()))
                                  for base in bases])
        release_with("v1.0.1", 1000001, False, ["1.0.0"])
        release_with("v1.0.2", 1000002, False, ["1.0.1", "0.9.0", "0.10.0"])
        release_with("v1.0.3", 1000003, True, ["1.0.2"])
        release_with("v1.0.4", 1000004, True, ["1.0.3", "1.0.2"])
        catalog = self.build()
        listed = {r["version"]: r.get("deltas") for r in catalog["apps"][0]["releases"]}
        self.assertEqual({v: d and [x["from"] for x in d] for v, d in listed.items()},
                         {"1.0.4": ["1.0.3", "1.0.2"], "1.0.3": None, "1.0.2": ["1.0.1", "0.10.0", "0.9.0"], "1.0.1": None})
        data = patch(self.keys.apps, version="1.0.4", base=b"1.0.3")
        self.assertEqual(listed["1.0.4"][0], {"from": "1.0.3", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        self.assertEqual(len(self.github.downloads), 4 + 5)
        again = self.build(json.loads(json.dumps(catalog)))
        self.assertEqual((again["apps"], len(self.github.downloads)), (catalog["apps"], 9))
        # A release the previous catalog listed before it had patches gains them.
        for record in catalog["apps"][0]["releases"]:
            record.pop("deltas", None)
        self.assertEqual(self.build(json.loads(json.dumps(catalog)))["apps"], again["apps"])
        self.assertEqual(len(self.github.downloads), 14)

    def test_a_patch_that_does_not_check_is_left_out(self):
        self.github.add("NBTFoundry/nf-doom", "v1.0.2", package(self.keys.apps), name="doom-1.0.2.nbt", more=[
            ("doom-1.0.2-from-1.0.1.nbtd", patch(self.keys.other)),
            ("doom-1.0.2-from-1.0.0.nbtd", patch(self.keys.apps, version="1.0.3")),
            ("doom-1.0.2-from-0.9.0.nbtd", patch(self.keys.apps)),
            ("doom-1.0.2-from-next.nbtd", patch(self.keys.apps)),
            ("other-1.0.2-from-0.9.0.nbtd", patch(self.keys.apps))])
        record, = self.build()["apps"][0]["releases"]
        self.assertEqual([d["from"] for d in record["deltas"]], ["0.9.0"])
        self.assertEqual(record["files"][0]["name"], "doom-1.0.2.nbt")

    def test_manager_patches_per_head_unit_and_the_whole_release(self):
        self.allow([{"id": "manager", "repo": "NBTFoundry/manager", "platforms": {self.X86: {}}}])
        evo, x86 = (patch(self.keys.manager, "manager", "0.60.0", base) for base in (b"evo", b"x86"))
        whole = patch(self.keys.manager, "manager", "0.60.0", None)
        self.github.add("NBTFoundry/manager", "v0.60.0", release(self.keys.manager, "0.60.0", 60000), name="nbt-manager-0.60.0.nbtr",
                        more=[("nbt-manager-0.60.0-x86.nbtr", release(self.keys.manager, "0.60.0", 60000, platform=self.X86)),
                              ("nbt-manager-0.60.0-from-0.59.0.nbtd", evo), ("nbt-manager-0.60.0-whole.nbtd", whole),
                              ("nbt-manager-0.60.0-x86-from-0.59.0.nbtd", x86),
                              # Its name and what it is made from must agree.
                              ("nbt-manager-0.60.0-from-0.58.0.nbtd", whole), ("nbt-manager-0.60.0-x86-whole.nbtd", x86)])
        catalog = self.build()

        def digests(app):
            return [(d.get("from"), d["sha256"]) for d in app["releases"][0]["deltas"]]
        self.assertEqual(digests(catalog["apps"][0]), [(None, hashlib.sha256(whole).hexdigest()),
                                                       ("0.59.0", hashlib.sha256(evo).hexdigest())])
        self.assertEqual(digests(catalog["platforms"][self.X86]["apps"][0]), [("0.59.0", hashlib.sha256(x86).hexdigest())])

    def test_patches_make_room_under_the_phones_limit(self):
        record = {"version": "1.0.0", "deltas": [{"from": f"0.0.{i}", "size": 1, "sha256": "0" * 64} for i in range(40)]}
        catalog = {"apps": [{"releases": [record, {"version": "0.9.0"}]}], "platforms": {}}
        with mock.patch.object(build_catalog, "CATALOG_MAX", 1500):
            build_catalog.make_room(catalog, lambda _: None)
        self.assertEqual([d["from"] for d in record["deltas"]], [f"0.0.{i}" for i in range(10)])
        with mock.patch.object(build_catalog, "CATALOG_MAX", 10):
            build_catalog.make_room(catalog, lambda _: None)
        self.assertNotIn("deltas", record)

    def test_original_nbt_release_under_platforms_only(self):
        self.original_nbt()
        catalog = self.build()
        evo, = catalog["apps"]
        x86, = catalog["platforms"][self.X86]["apps"]
        # NBT Evo's list is as before: never an x86 file, which older phones would offer an NBT Evo.
        self.assertEqual(self.files(evo), [[("nbt-manager-0.49.0.nbtr", "0.49.0")], [("nbt-manager-0.48.0.nbtr", "0.48.0")]])
        # The release without an x86 file is not listed for the original NBT.
        self.assertEqual(self.files(x86), [[("nbt-manager-0.49.0-x86.nbtr", "0.49.0")]])
        self.assertEqual({p: len(v["apps"]) for p, v in catalog["platforms"].items()}, {self.X86: 1, self.ENTRYNAV2: 0})
        # The same shape as `apps`.
        self.assertEqual(set(x86), set(evo))
        self.assertEqual(set(x86["releases"][0]), set(evo["releases"][0]))
        self.assertEqual(set(x86["releases"][0]["files"][0]), set(evo["releases"][0]["files"][0]))
        self.assertEqual((x86["id"], x86["summary"], x86["releases"][0]["prerelease"]), ("manager", evo["summary"], True))
        self.assertEqual(x86["releases"][0]["files"][0]["format"], "NBTRLS3")
        # Each file verified once, and taken from the published catalog afterwards.
        self.assertEqual(len(self.github.downloads), 3)
        again = self.build(json.loads(json.dumps(catalog)))
        self.assertEqual(len(self.github.downloads), 3)
        self.assertEqual((again["apps"], again["platforms"]), (catalog["apps"], catalog["platforms"]))

    def test_a_file_verified_for_one_head_unit_is_not_taken_for_the_other(self):
        self.original_nbt()
        catalog = self.build()
        # A catalog whose NBT Evo list held the x86 file's asset: not a verification for the original NBT.
        x86 = catalog["platforms"][self.X86]["apps"][0]["releases"][0]
        catalog["apps"][0]["releases"].append(x86)
        catalog["platforms"][self.X86]["apps"] = []
        self.build(catalog)
        self.assertEqual(len(self.github.downloads), 4)

    def test_original_nbt_withdrawn_and_summary(self):
        self.original_nbt(withdrawn=["0.49.0"], summary="First test release for the original NBT.")
        catalog = self.build()
        self.assertEqual(self.versions(catalog), [("0.49.0", True), ("0.48.0", False)])
        x86, = catalog["platforms"][self.X86]["apps"]
        self.assertEqual((x86["releases"], x86["summary"]), ([], "First test release for the original NBT."))

    def test_applications_without_platforms_are_nbt_evo_only(self):
        self.github.add("NBTFoundry/nf-doom", "v1.0.2", package(self.keys.apps), name="doom-1.0.2.nbt",
                        more=[("doom-1.0.2-x86.nbt", package(self.keys.apps, platform=self.X86))])
        catalog = self.build()
        # NBT Evo's file alone, though the release has another: never the x86 one.
        self.assertEqual(self.files(catalog["apps"][0]), [[("doom-1.0.2.nbt", "1.0.2")]])
        self.assertEqual(catalog["platforms"], {self.X86: {"apps": []}, self.ENTRYNAV2: {"apps": []}})
        self.assertEqual(len(self.github.downloads), 1)
        # Listed for the original NBT: its -x86.nbt.
        self.allow([{"id": "doom", "repo": "NBTFoundry/nf-doom", "platforms": {self.X86: {}}}])
        catalog = self.build()
        self.assertEqual(self.files(catalog["apps"][0]), [[("doom-1.0.2.nbt", "1.0.2")]])
        self.assertEqual(self.files(catalog["platforms"][self.X86]["apps"][0]), [[("doom-1.0.2-x86.nbt", "1.0.2")]])

    def test_a_file_for_the_other_head_unit_is_refused(self):
        # Named for NBT Evo, built for the original NBT, and the other way round: both left out.
        self.allow([{"id": "manager", "repo": "NBTFoundry/manager", "platforms": {self.X86: {}}}])
        self.github.add("NBTFoundry/manager", "v0.49.0", release(self.keys.manager, "0.49.0", 49000, platform=self.X86),
                        name="nbt-manager-0.49.0.nbtr",
                        more=[("nbt-manager-0.49.0-x86.nbtr", release(self.keys.manager, "0.49.0", 49000))])
        said = []
        catalog = build_catalog.build(self.apps, self.keys.folder, None, log=said.append)
        self.assertEqual(catalog["apps"][0]["releases"], [])
        self.assertEqual(catalog["platforms"][self.X86]["apps"][0]["releases"], [])
        self.assertTrue(any("nbt-manager-0.49.0.nbtr is for qnx6.5-x86, not qnx6.5-armv7le" in line for line in said), said)
        self.assertTrue(any("nbt-manager-0.49.0-x86.nbtr is for qnx6.5-armv7le, not qnx6.5-x86" in line for line in said), said)
        self.allow([{"id": "doom", "repo": "NBTFoundry/nf-doom"}])
        self.github.add("NBTFoundry/nf-doom", "v1.0.2", package(self.keys.apps, platform=self.X86))
        self.assertEqual(self.versions(self.build()), [])

    def test_entrynav2_has_its_own_manager(self):
        self.allow([{"id": "manager", "repo": "NBTFoundry/manager", "platforms": {self.ENTRYNAV2: {}}}])
        self.github.add("NBTFoundry/manager", "v0.54.0", release(self.keys.manager, "0.54.0", 54000), True,
                        name="nbt-manager-0.54.0.nbtr",
                        more=[("nbt-manager-0.54.0-entrynav2.nbtr",
                               release(self.keys.manager, "0.54.0", 54000, platform=self.ENTRYNAV2))])
        catalog = self.build()
        self.assertEqual(self.files(catalog["apps"][0]), [[("nbt-manager-0.54.0.nbtr", "0.54.0")]])
        self.assertEqual(self.files(catalog["platforms"][self.ENTRYNAV2]["apps"][0]),
                         [[("nbt-manager-0.54.0-entrynav2.nbtr", "0.54.0")]])

    def test_entrynav2_takes_nbt_evo_files_the_runner_runs(self):
        repo = "NBTFoundry/nf-doom"
        self.allow([{"id": "doom", "repo": repo, "platforms": {self.ENTRYNAV2: {"since": "1.4.0", "summary": "Doom."}}}])
        for version, sequence, uses in (("1.3.0", 13000, "show,runner"), ("1.4.0", 14000, "show,runner"),
                                        ("1.4.1", 14001, "show"), ("1.5.0", 15000, "show,runner")):
            self.github.add(repo, f"v{version}", package(self.keys.apps, version=version, sequence=sequence, uses=uses),
                            name=f"doom-{version}.nbt")
        catalog = self.build()
        app, = catalog["platforms"][self.ENTRYNAV2]["apps"]
        # From `since` on, never a release nbt-runner does not run; the files are NBT EVO's.
        self.assertEqual(self.files(app), [[("doom-1.5.0.nbt", "1.5.0")], [("doom-1.4.0.nbt", "1.4.0")]])
        self.assertEqual((app["summary"], catalog["apps"][0]["summary"] == app["summary"]), ("Doom.", False))
        self.assertEqual(len(self.versions(catalog)), 4)
        self.assertEqual(len(self.github.downloads), 4)

    def test_releases_without_the_file_are_not_attempts(self):
        # The original NBT's few releases are found behind many NBT Evo ones.
        self.original_nbt()
        for minor in range(50, 50 + build_catalog.ATTEMPTS + 2):
            self.github.add("NBTFoundry/manager", f"v0.{minor}.0", release(self.keys.manager, f"0.{minor}.0", minor * 1000),
                            name=f"nbt-manager-0.{minor}.0.nbtr")
        catalog = self.build()
        self.assertEqual(len(self.versions(catalog)), build_catalog.KEEP)
        self.assertEqual(self.files(catalog["platforms"][self.X86]["apps"][0]), [[("nbt-manager-0.49.0-x86.nbtr", "0.49.0")]])

    def test_platform_beta_requires_matching_signed_version_and_prerelease(self):
        repo = "NBTFoundry/manager"
        beta = {"tag": "nbt-test-1", "version": "0.50.4-aa1"}
        self.allow([{"id": "manager", "repo": repo, "platforms": {self.X86: {"beta": beta}}}])
        self.github.add(repo, beta["tag"], release(self.keys.manager, beta["version"], 50004, platform=self.X86),
                        prerelease=True, name="nbt-manager-0.50.4-aa1-x86.nbtr")
        test = self.github.by_repo[repo][0]
        with mock.patch.object(build_catalog, "get_json", return_value=test):
            catalog = self.build()
            self.assertFalse(catalog["apps"][0]["releases"])
            record, = catalog["platforms"][self.X86]["apps"][0]["releases"]
            self.assertTrue(record["prerelease"])
            self.assertEqual(record["version"], beta["version"])
            test["prerelease"] = False
            self.assertFalse(self.build()["platforms"][self.X86]["apps"][0]["releases"])
            test["prerelease"] = True
            test["assets"][0]["path"].write_bytes(release(self.keys.manager, "0.50.5", 50005, platform=self.X86))
            self.assertFalse(self.build()["platforms"][self.X86]["apps"][0]["releases"])

    def test_allowlist_checks(self):
        for entry in ({"id": "Doom", "repo": "a/b"}, {"id": "doom", "repo": "a"},
                      {"id": "doom", "repo": "a/b", "icon": "../x.png"}, {"id": "doom", "repo": "a/b", "extra": 1},
                      {"id": "doom", "repo": "a/b", "cover": "icons/x.png"}, {"id": "doom", "repo": "a/b", "title": ""},
                      {"id": "doom", "repo": "a/b", "featured": "yes"},
                      {"id": "doom", "repo": "a/b", "guide": "https://example.org/x.html"},
                      {"id": "doom", "repo": "a/b", "guide": "../index.html"},
                      {"id": "doom", "repo": "a/b", "platforms": ["qnx6.5-x86"]},
                      {"id": "doom", "repo": "a/b", "platforms": {"qnx6.5-armv7le": {}}},
                      {"id": "doom", "repo": "a/b", "platforms": {"qnx6.5-x86": {"name": "x"}}},
                      {"id": "doom", "repo": "a/b", "platforms": {"qnx6.5-x86": {"since": "1.0.0"}}},
                      {"id": "doom", "repo": "a/b", "platforms": {"linux3.12-armv7hf": {"since": "1"}}},
                      {"id": "doom", "repo": "a/b", "platforms": {"qnx6.5-x86": {"withdrawn": "1.0.0"}}},
                      {"id": "doom", "repo": "a/b", "platforms": {"qnx6.5-x86": {"summary": ""}}}):
            self.allow([entry])
            with self.assertRaises(SystemExit):
                build_catalog.load_allowlist(self.apps)

    def test_landing_page_fields(self):
        self.allow([{"id": "doom", "repo": "NBTFoundry/nf-doom", "title": "Doom", "featured": True,
                     "icon": "icons/doom.svg", "cover": "screens/doom.webp", "guide": "games.html"}])
        app = self.build()["apps"][0]
        self.assertEqual((app["title"], app["featured"], app["icon"], app["cover"], app["guide"]),
                         ("Doom", True, "icons/doom.svg", "screens/doom.webp", "games.html"))
        self.allow([{"id": "doom", "repo": "NBTFoundry/nf-doom"}])
        app = self.build()["apps"][0]
        self.assertEqual((app["title"], app["featured"], app["cover"], app["guide"]), (None, False, None, None))

    def test_a_cover_in_the_site_carries_its_digest(self):
        self.allow([{"id": "doom", "repo": "NBTFoundry/nf-doom", "cover": "screens/doom.webp"}])
        self.assertNotIn("coverSha256", self.build()["apps"][0])
        screens = Path(self.folder, "site", "screens")
        screens.mkdir(parents=True)
        (screens / "doom.webp").write_bytes(b"RIFF picture")
        self.assertEqual(self.build()["apps"][0]["coverSha256"], hashlib.sha256(b"RIFF picture").hexdigest())

    def test_crash_intake_endpoint(self):
        self.apps.write_text(json.dumps({
            "crashIntake": "https://crash.example.test",
            "apps": [{"id": "doom", "repo": "NBTFoundry/nf-doom", "name": "Doom",
                      "summary": "Doom", "license": "GPL-2.0", "category": "game"}],
        }))
        self.github.add("NBTFoundry/nf-doom", "v1.0.0", package(self.keys.apps), False)
        self.assertEqual(self.build()["crashIntake"], "https://crash.example.test")
        for bad in ("http://crash.example.test", "https://crash.example.test/",
                    "https://crash.example.test/v1?x=1", "https://user@crash.example.test", ""):
            self.apps.write_text(json.dumps({
                "crashIntake": bad,
                "apps": [{"id": "doom", "repo": "NBTFoundry/nf-doom", "name": "Doom",
                          "summary": "Doom", "license": "GPL-2.0", "category": "game"}],
            }))
            with self.assertRaises(SystemExit):
                build_catalog.load_crash_intake(self.apps)

    def test_phone_build(self):
        phone = {"version": "0.4.0", "build": 1014, "runtime": "0.4.0-f0f4e761e3e6"}
        self.apps.write_text(json.dumps({"phone": phone, "apps": [
            {"id": "doom", "repo": "NBTFoundry/nf-doom", "name": "Doom", "summary": "Doom", "license": "GPL-2.0",
             "category": "game"}]}))
        self.assertEqual(self.build()["phone"], phone)
        for bad in ({**phone, "build": "1014"}, {**phone, "build": True}, {**phone, "runtime": "0.4.0"},
                    {**phone, "runtime": "0.3.0-f0f4e761e3e6"}, {**phone, "version": "v0.4"}, {**phone, "extra": 1}):
            self.apps.write_text(json.dumps({"phone": bad, "apps": []}))
            with self.assertRaises(SystemExit):
                build_catalog.load_phone(self.apps)
        self.allow([{"id": "doom", "repo": "NBTFoundry/nf-doom"}])
        self.assertNotIn("phone", self.build())

    def test_phone_from_google_play(self):
        old = {"version": "0.4.0", "build": 1014, "runtime": "0.4.0-f0f4e761e3e6"}
        new = {"version": "0.5.0", "build": 1015, "runtime": "0.5.0-e0ba4cead921"}
        hold, now = build_catalog.PHONE_HOLD, 2_000_000_000
        choose = build_catalog.choose_phone
        # Nothing newer, or nothing found: the newest of apps.json's and the published one.
        self.assertEqual(choose(old, None, None, now), (old, None))
        self.assertEqual(choose(None, {"phone": new}, None, now), (new, None))
        self.assertEqual(choose(new, {"phone": old}, old, now), (new, None))
        self.assertEqual(choose(old, {"phone": new}, old, now), (new, None))
        # A new build waits PHONE_HOLD from when it was first seen, then replaces the old one.
        phone, waiting = choose(old, {"phone": old}, new, now)
        self.assertEqual((phone, waiting), (old, {**new, "seen": build_catalog.stamp(now)}))
        self.assertEqual(choose(old, {"phone": old, "phoneNext": waiting}, new, now + hold - 1), (old, waiting))
        self.assertEqual(choose(old, {"phone": old, "phoneNext": waiting}, new, now + hold), (new, None))
        # Seen for another build, or a bad stamp: the clock starts again.
        self.assertEqual(choose(old, {"phoneNext": {**waiting, "build": 1016}}, new, now)[1]["seen"],
                         build_catalog.stamp(now))
        self.assertEqual(choose(old, {"phoneNext": {**waiting, "seen": "soon"}}, new, now)[1]["seen"],
                         build_catalog.stamp(now))
        # A newer build while one waits: the waiting one is offered once its hold ran out, even
        # if no run came at that time; the newer one then waits its own.
        newer = {"version": "0.6.0", "build": 1016, "runtime": "0.6.0-0123456789ab"}
        self.assertEqual(choose(old, {"phone": old, "phoneNext": waiting}, newer, now + hold - 1),
                         (old, {**newer, "seen": build_catalog.stamp(now + hold - 1)}))
        self.assertEqual(choose(old, {"phone": old, "phoneNext": waiting}, newer, now + 2 * hold),
                         (new, {**newer, "seen": build_catalog.stamp(now + 2 * hold)}))
        self.assertEqual(choose(old, {"phone": old, "phoneNext": waiting}, None, now + hold), (new, None))
        self.assertEqual(choose(old, {"phone": old, "phoneNext": {**waiting, "runtime": "x"}}, None, now + hold),
                         (old, None))
        # Malformed answers or published values are left out.
        self.assertEqual(choose(old, {"phone": {**new, "runtime": "0.4.0-e0ba4cead921"}}, None, now), (old, None))
        self.assertEqual(choose(old, None, {**new, "runtime": None}, now), (old, None))
        self.assertEqual(choose(None, None, None, now), (None, None))

    def test_google_play_tracks(self):
        tracks = [{"track": "production"}, {"track": "beta", "releases": []},
                  {"track": "alpha", "releases": [{"versionCodes": ["1015"], "status": "completed"},
                                                  {"versionCodes": ["1016"], "status": "halted"},
                                                  {"versionCodes": ["1017"], "status": "draft"}]},
                  {"track": "internal", "releases": [{"versionCodes": ["1020"], "status": "completed"}]}]
        self.assertEqual(play_build.served(tracks), ("alpha", 1015))
        tracks[0]["releases"] = [{"versionCodes": ["1014"], "status": "completed"},
                                 {"versionCodes": ["1015"], "status": "inProgress", "userFraction": 0.2}]
        self.assertEqual(play_build.served(tracks), ("production", 1015))
        self.assertIsNone(play_build.served([{"track": "internal", "releases": tracks[3]["releases"]}]))
        builds = [{"appBuildVersion": "1015", "appVersion": "0.5.0", "runtime": {"version": "0.5.0-e0ba4cead921"}},
                  {"appBuildVersion": "1014", "appVersion": "0.4.0", "runtime": None}]
        self.assertEqual(play_build.described(builds, 1015),
                         {"version": "0.5.0", "build": 1015, "runtime": "0.5.0-e0ba4cead921"})
        self.assertEqual(play_build.described(builds, 1014)["runtime"], None)
        self.assertIsNone(play_build.described(builds, 1013))
        self.assertEqual(play_build.lookup({})[0], None)

    def test_github_builds_ledger_lookup(self):
        ledger = {
            "schema": 1,
            "builds": [
                {"platform": "android", "channel": "production", "version": "0.9.1", "build": 9001,
                 "runtime": "0.9.1-aaaaaaaaaaaa", "commit": "a" * 40, "created": "2026-12-08T12:00:00Z"},
                {"platform": "ios", "channel": "production", "version": "0.9.1", "build": 9001,
                 "runtime": "0.9.1-bbbbbbbbbbbb", "commit": "a" * 40, "created": "2026-12-08T12:00:00Z"},
            ],
        }
        self.assertEqual(
            play_build.describe_build(9001, "ANDROID", env={}, fetch=lambda _url: ledger),
            {"version": "0.9.1", "build": 9001, "runtime": "0.9.1-aaaaaaaaaaaa"},
        )
        self.assertEqual(
            play_build.describe_build(9001, "IOS", env={}, fetch=lambda _url: ledger),
            {"version": "0.9.1", "build": 9001, "runtime": "0.9.1-bbbbbbbbbbbb"},
        )
        self.assertIsNone(play_build.describe_build(9002, "ANDROID", env={}, fetch=lambda _url: ledger))

        def missing(_url):
            raise urllib.error.HTTPError(_url, 404, "Not Found", {}, io.BytesIO(b""))

        self.assertEqual(play_build.github_builds("ANDROID", fetch=missing), [])
        with unittest.mock.patch.object(
            play_build, "expo_builds",
            return_value=[{"appBuildVersion": "1015", "appVersion": "0.5.0", "runtime": {"version": "0.5.0-e0ba4cead921"}}],
        ):
            self.assertEqual(
                play_build.describe_build(1015, "ANDROID", env={"EXPO_TOKEN": "tok"}, fetch=missing),
                {"version": "0.5.0", "build": 1015, "runtime": "0.5.0-e0ba4cead921"},
            )
            self.assertIsNone(play_build.describe_build(1015, "ANDROID", env={}, fetch=missing))

        with unittest.mock.patch.object(testflight_build, "asc_token", return_value="jwt"), \
             unittest.mock.patch.object(
                 testflight_build, "asc_builds",
                 return_value={"data": [{"attributes": {"version": "9001"}, "relationships": {"buildBetaDetail": {"data": {"id": "b1"}}}}],
                               "included": [{"type": "buildBetaDetails", "id": "b1", "attributes": {"externalBuildState": "IN_BETA_TESTING"}}]},
             ), \
             unittest.mock.patch.object(
                 play_build, "describe_build",
                 return_value={"version": "0.9.1", "build": 9001, "runtime": "0.9.1-bbbbbbbbbbbb"},
             ):
            found, msg = testflight_build.lookup({"ASC_KEY_ID": "k", "ASC_ISSUER_ID": "i", "ASC_PRIVATE_KEY": "p"})
            self.assertEqual(found["build"], 9001)
            self.assertIn("9001", msg)

    def test_testflight_builds(self):
        answer = {"data": [
            {"attributes": {"version": "6"}, "relationships": {"buildBetaDetail": {"data": {"id": "b6"}}}},
            {"attributes": {"version": "5"}, "relationships": {"buildBetaDetail": {"data": {"id": "b5"}}}},
            {"attributes": {"version": "4"}, "relationships": {"buildBetaDetail": {"data": {"id": "b4"}}}},
            {"attributes": {"version": "x"}, "relationships": {"buildBetaDetail": {"data": {"id": "bx"}}}}],
            "included": [{"type": "buildBetaDetails", "id": "b6", "attributes": {"externalBuildState": "IN_BETA_REVIEW"}},
                         {"type": "buildBetaDetails", "id": "b5", "attributes": {"externalBuildState": "IN_BETA_TESTING"}},
                         {"type": "buildBetaDetails", "id": "b4", "attributes": {"externalBuildState": "IN_BETA_TESTING"}},
                         {"type": "buildBetaDetails", "id": "bx", "attributes": {"externalBuildState": "IN_BETA_TESTING"}}]}
        # Build 6 is still in review: 5, the newest external testers get.
        self.assertEqual(testflight_build.in_testing(answer), 5)
        self.assertIsNone(testflight_build.in_testing({"data": answer["data"][:1], "included": answer["included"]}))
        self.assertIsNone(testflight_build.in_testing({}))
        self.assertEqual(testflight_build.lookup({})[0], None)
        # Newer of the published and the found build, never going back.
        five = {"version": "0.6.3", "build": 5, "runtime": "0.6.3-9f2a71cc1825"}
        six = {**five, "build": 6}
        self.assertEqual(build_catalog.choose_ios({"ios": five}, six), six)
        self.assertEqual(build_catalog.choose_ios({"ios": six}, five), six)
        self.assertEqual(build_catalog.choose_ios(None, {**six, "runtime": None}), None)
        self.assertEqual(build_catalog.choose_ios({"ios": "x"}, five), five)

    def test_testflight_token(self):
        with tempfile.TemporaryDirectory() as work:
            key = Path(work) / "key.p8"
            subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                            "-out", str(key)], check=True, capture_output=True)
            token = testflight_build.asc_token("KEY123", "issuer", key.read_text(), now=1_000)
            head, claims, signature = token.split(".")
            pad = lambda part: base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))  # noqa: E731
            self.assertEqual(json.loads(pad(head)), {"alg": "ES256", "kid": "KEY123", "typ": "JWT"})
            self.assertEqual(json.loads(pad(claims)),
                             {"iss": "issuer", "iat": 1_000, "exp": 1_600, "aud": "appstoreconnect-v1"})
            raw = pad(signature)
            self.assertEqual(len(raw), 64)
            # Back to DER, then openssl verifies it with the public key.
            def integer(value):
                value = value.lstrip(b"\0") or b"\0"
                value = b"\0" + value if value[0] & 0x80 else value
                return bytes([2, len(value)]) + value
            body = integer(raw[:32]) + integer(raw[32:])
            (Path(work) / "sig").write_bytes(bytes([0x30, len(body)]) + body)
            subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(Path(work) / "pub.pem")],
                           check=True, capture_output=True)
            verified = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(Path(work) / "pub.pem"),
                                       "-signature", str(Path(work) / "sig")],
                                      input=f"{head}.{claims}".encode(), capture_output=True)
            self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)

    def test_repository_allowlist(self):
        entries = build_catalog.load_allowlist(ROOT / "apps.json")
        self.assertGreater(len(entries), 1)
        for entry in entries:
            for field in ("icon", "cover", "guide"):
                if entry.get(field):
                    self.assertTrue((ROOT / "site" / entry[field]).is_file(), entry[field])


class SiteTest(unittest.TestCase):
    def test_render(self):
        catalog = {"schema": 1, "generated": "2026-11-23T09:00:00Z", "apps": [
            {"id": "x", "name": "<b>X</b>", "summary": "s", "repo": "NBTFoundry/nf-x", "license": "MPL-2.0",
             "category": "game", "icon": None, "releases": []}]}
        with tempfile.TemporaryDirectory() as out:
            render_site.render(catalog, ROOT / "site", Path(out, "site"))
            self.assertEqual(json.loads(Path(out, "site", "catalog.json").read_text()), catalog)
            self.assertTrue(Path(out, "site", "apps.js").is_file())
            page = Path(out, "site", "index.html").read_text()
            self.assertRegex(page, r'src="apps\.js\?v=[0-9a-f]{12}"')
            self.assertRegex(page, r'href="style\.css\?v=[0-9a-f]{12}"')
            self.assertFalse(list(Path(out, "site").rglob("*.license")))
            with self.assertRaises(SystemExit):
                render_site.render({"apps": None}, ROOT / "site", Path(out, "bad"))


if __name__ == "__main__":
    unittest.main()
