#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Builds catalog.json: for each application in apps.json, its newest releases
(stable ones, and pre-releases newer than the newest stable one), with the
signed files the phone app downloads. Every file is downloaded once and
verified (tools/nbt_files.py); a file the previous catalog already verified
(same asset, same update time) is taken from it. NBT EVO's files are `apps`;
another head unit's, for the applications apps.json lists for it, are
`platforms.<platform>.apps`, in the same shape. The releases a phone offers also list their
patches (`deltas`), each downloaded and verified once like the files."""

import argparse
import calendar
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog_icons
import nbt_files
import installer_cores  # noqa: E402
import play_build  # noqa: E402
import testflight_build  # noqa: E402

SCHEMA = 1
API = "https://api.github.com"
DOWNLOAD_MAX = 200 * 1024 * 1024
KEEP = 6
ATTEMPTS = KEEP + 4
DELTAS = 40  # patches listed per release; the manager's release tool makes 31 at most
# The phone app refuses a catalog over 1 MiB: patches, which only save a transfer, make room.
CATALOG_MAX = 1000 * 1000
TAG = re.compile(r"v(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\Z")
REPO = re.compile(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}\Z")
ICON = re.compile(r"icons/[a-z0-9_-]{1,48}\.(png|svg|webp)\Z")
COVER = re.compile(r"screens/[a-z0-9_-]{1,48}\.(png|webp)\Z")
GUIDE = re.compile(r"[a-z0-9-]{1,48}\.html\Z")
TEXT_LIMITS = {"name": 40, "summary": 160, "license": 80, "category": 20}
NOTES_LINES, NOTES_LINE = 24, 300
# Each head unit (the platform its files' manifests name) and how its release files are told
# apart: <name><suffix>.nbtr or .nbt. NBT EVO's are the catalog's `apps`, as every phone and
# installer reads them; the others' are in `platforms`: the NBT's are `platforms["qnx6.5-x86"].apps`, which older ones
# never read (they would offer an x86 release to an NBT EVO).
EVO = "qnx6.5-armv7le"
PLATFORMS = {EVO: "", "qnx6.5-x86": "-x86", "linux3.12-armv7hf": "-entrynav2"}
PLATFORM_FIELDS = {"withdrawn", "summary", "beta", "since"}
# The head units that take NBT EVO's application files, those nbt-runner runs (capability
# `runner`): their list is made from NBT EVO's, from the version `since` on.
RUNNER_PLATFORMS = {"linux3.12-armv7hf"}


def fail(message):
    raise SystemExit(f"apps.json: {message}")


def load_allowlist(path):
    """The reviewed list of applications (README.md, "Adding an application")."""
    entries = json.loads(Path(path).read_text(encoding="utf-8")).get("apps")
    if not isinstance(entries, list) or not entries:
        fail("no apps")
    seen = set()
    for entry in entries:
        app = entry.get("id")
        if not isinstance(app, str) or not (app == "manager" or nbt_files.APP.fullmatch(app)) or app in seen:
            fail(f"bad or repeated id {app!r}")
        seen.add(app)
        if not isinstance(entry.get("repo"), str) or not REPO.fullmatch(entry["repo"]):
            fail(f"{app}: bad repo")
        for field, limit in TEXT_LIMITS.items():
            value = entry.get(field)
            if not isinstance(value, str) or not 0 < len(value) <= limit or value != value.strip():
                fail(f"{app}: {field} must be 1 to {limit} characters")
        if entry.get("icon") is not None and not (isinstance(entry["icon"], str) and ICON.fullmatch(entry["icon"])):
            fail(f"{app}: icon must be icons/<name>.png|svg|webp")
        if entry.get("iconSource") is not None and not (isinstance(entry["iconSource"], str) and catalog_icons.SOURCE.fullmatch(entry["iconSource"])):
            fail(f"{app}: iconSource must be release/<name>.png or release/icons/<name>.png")
        if entry.get("cover") is not None and not (isinstance(entry["cover"], str) and COVER.fullmatch(entry["cover"])):
            fail(f"{app}: cover must be screens/<name>.png|webp")
        if entry.get("guide") is not None and not (isinstance(entry["guide"], str) and GUIDE.fullmatch(entry["guide"])):
            fail(f"{app}: guide must be <name>.html")
        title = entry.get("title")
        if title is not None and not (isinstance(title, str) and 0 < len(title) <= 40 and title == title.strip()):
            fail(f"{app}: title must be 1 to 40 characters")
        if not isinstance(entry.get("featured", False), bool):
            fail(f"{app}: featured must be true or false")
        withdrawn = entry.get("withdrawn", [])
        if not isinstance(withdrawn, list) or not all(isinstance(v, str) for v in withdrawn):
            fail(f"{app}: withdrawn must list versions")
        # The other head units the application is listed for: {platform: {withdrawn, summary}}.
        others = entry.get("platforms", {})
        if not isinstance(others, dict) or not set(others) <= set(PLATFORMS) - {EVO}:
            fail(f"{app}: platforms must map {sorted(set(PLATFORMS) - {EVO})} to their settings")
        for platform, extra in others.items():
            if not isinstance(extra, dict) or not set(extra) <= PLATFORM_FIELDS:
                fail(f"{app}: platforms.{platform} may only hold {sorted(PLATFORM_FIELDS)}")
            if "beta" in extra:
                beta = extra["beta"]
                if not (isinstance(beta, dict) and set(beta) == {"tag", "version"}
                        and all(isinstance(v, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,47}", v)
                                for v in beta.values()) and not tag_version(beta["tag"], app)):
                    fail(f"{app}: expected a separate beta tag and version")
            if "since" in extra and not (platform in RUNNER_PLATFORMS and app != "manager"
                                         and isinstance(extra["since"], str) and tag_version(f"v{extra['since']}", app)):
                fail(f"{app}: platforms.{platform}.since must be a version, for an application on {sorted(RUNNER_PLATFORMS)}")
            listed = extra.get("withdrawn", [])
            if not isinstance(listed, list) or not all(isinstance(v, str) for v in listed):
                fail(f"{app}: platforms.{platform}.withdrawn must list versions")
            summary = extra.get("summary", entry["summary"])
            if not isinstance(summary, str) or not 0 < len(summary) <= TEXT_LIMITS["summary"] or summary != summary.strip():
                fail(f"{app}: platforms.{platform}.summary must be 1 to {TEXT_LIMITS['summary']} characters")
        unknown = set(entry) - {"id", "repo", "icon", "iconSource", "cover", "guide", "title", "featured", "withdrawn",
                                "platforms", *TEXT_LIMITS}
        if unknown:
            fail(f"{app}: unknown fields {sorted(unknown)}")
    return entries


PHONE_VERSION = re.compile(r"(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\Z")
PHONE_RUNTIME = re.compile(r"(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})-[0-9a-f]{12}\Z")


def valid_phone(phone):
    return (isinstance(phone, dict) and set(phone) == {"version", "build", "runtime"}
            and isinstance(phone["version"], str) and bool(PHONE_VERSION.fullmatch(phone["version"]))
            and isinstance(phone["build"], int) and not isinstance(phone["build"], bool) and 0 < phone["build"] < 2**31
            and isinstance(phone["runtime"], str) and bool(PHONE_RUNTIME.fullmatch(phone["runtime"]))
            and phone["runtime"].startswith(phone["version"] + "-"))


def load_phone(path):
    """Optional: the phone app's newest build on Google Play (version, build number, runtime),
    for the phone's "new version on Google Play" bar. CI finds newer ones by itself (choose_phone)."""
    phone = json.loads(Path(path).read_text(encoding="utf-8")).get("phone")
    if phone is None:
        return None
    if not valid_phone(phone):
        fail("phone must be {version: X.Y.Z, build: <Play version code>, runtime: X.Y.Z-<12 hex>}")
    return dict(phone)


# A build Google Play lists may still be in review: the catalog offers it this long after it
# was first seen there.
PHONE_HOLD = 3 * 3600


def stamp(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def waited(waiting, now):
    """`phoneNext` of the published catalog as (build, seconds when first seen), or (None, None)."""
    if not isinstance(waiting, dict) or not isinstance(waiting.get("seen"), str):
        return None, None
    build = {key: waiting.get(key) for key in ("version", "build", "runtime")}
    try:
        seen = min(now, calendar.timegm(time.strptime(waiting["seen"], "%Y-%m-%dT%H:%M:%SZ")))
    except ValueError:
        return None, None
    return (build, seen) if valid_phone(build) else (None, None)


def choose_phone(listed, previous, found, now):
    """(`phone`, `phoneNext`): the newest of apps.json's build (`listed`), the published
    catalog's and the one Google Play serves (`found`, play_build.lookup), never going back;
    `found` only PHONE_HOLD after it was first seen, meanwhile kept in `phoneNext` with `seen`.
    A waiting build whose hold ran out is offered even when a newer one has come since (runs
    can be hours apart: GitHub drops scheduled ones); the newer one then waits its own hold."""
    previous = previous if isinstance(previous, dict) else {}
    known = [p for p in (listed, previous.get("phone")) if valid_phone(p)]
    waiting, seen = waited(previous.get("phoneNext"), now)
    if waiting and now - seen >= PHONE_HOLD:
        known.append(waiting)
    phone = dict(max(known, key=lambda p: p["build"])) if known else None
    if not valid_phone(found) or (phone and found["build"] <= phone["build"]):
        return phone, None
    if not waiting or waiting["build"] != found["build"]:
        seen = now
    if now - seen >= PHONE_HOLD:
        return dict(found), None
    return phone, {**found, "seen": stamp(seen)}


def choose_ios(previous, found):
    """`ios`: the newer of the published catalog's iPhone build and the one TestFlight gives
    external testers (`found`, testflight_build.lookup), never going back. No hold: Apple says
    when a build reached the testers."""
    known = [p for p in ((previous or {}).get("ios") if isinstance(previous, dict) else None, found) if valid_phone(p)]
    return dict(max(known, key=lambda p: p["build"])) if known else None


def load_crash_intake(path):
    """Optional HTTPS endpoint for scrubbed car crash report uploads."""
    url = json.loads(Path(path).read_text(encoding="utf-8")).get("crashIntake")
    if url is None:
        return None
    if not isinstance(url, str) or not url or url != url.strip() or any(ch.isspace() for ch in url):
        fail("crashIntake must be an HTTPS URL")
    parsed = urllib.parse.urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or url.endswith("/")
        or parsed.query
        or parsed.fragment
    ):
        fail(f"bad crashIntake URL {url!r}")
    return url


def request(url, token, accept="application/vnd.github+json"):
    headers = {"Accept": accept, "User-Agent": "nbtfoundry-catalog", "X-GitHub-Api-Version": "2022-11-28"}
    req = urllib.request.Request(url, headers=headers)
    if token and url.startswith(API + "/"):
        # Never forwarded on a redirect (downloads redirect to another host).
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    return urllib.request.urlopen(req, timeout=60)


def tag_version(tag, app):
    """(X, Y, Z) of a release tag vX.Y.Z, or <app>-vX.Y.Z in a repository that releases several
    applications (NBTFoundry/community-apps); None for any other tag."""
    prefix = f"{app}-"
    match = TAG.fullmatch(tag[len(prefix):] if app and tag.startswith(prefix) else tag)
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def get_json(url, token):
    with request(url, token) as response:
        return json.load(response)


def releases(repo, token, app=None):
    """Published releases of the application, newest version first. GitHub's
    release list can miss new releases for hours (manager 0.20.0 and 0.20.1,
    2 December 2026), its tag list does not: a tag newer than every listed
    release is looked up by its name."""
    found, tags = [], set()
    for release in get_json(f"{API}/repos/{repo}/releases?per_page=100", token):
        match = tag_version(release.get("tag_name") or "", app)
        if match and not release.get("draft"):
            found.append((match, release))
            tags.add(release["tag_name"])
    newest = max((match for match, _ in found), default=None)
    for tag in get_json(f"{API}/repos/{repo}/tags?per_page=100", token):
        name = tag.get("name") or ""
        match = tag_version(name, app)
        if not match or name in tags or (newest and match <= newest):
            continue
        try:
            release = get_json(f"{API}/repos/{repo}/releases/tags/{urllib.parse.quote(name, safe='')}", token)
        except urllib.error.HTTPError as error:
            if error.code == 404:  # a tag without a release (yet)
                continue
            raise
        if release.get("tag_name") == name and not release.get("draft"):
            found.append((match, release))
            tags.add(name)
    return [release for _, release in sorted(found, key=lambda item: item[0], reverse=True)]


def download(asset, target):
    """The public download (the phone's URL), checked against the announced size; its SHA-256."""
    size = asset["size"]
    if not 0 < size <= DOWNLOAD_MAX:
        raise nbt_files.Invalid("size")
    written, digest = 0, nbt_files.hashlib.sha256()
    with request(asset["browser_download_url"], None, "application/octet-stream") as response, \
            target.open("wb") as out:
        while True:
            block = response.read(1 << 20)
            if not block:
                break
            written += len(block)
            if written > size:
                raise nbt_files.Invalid("larger than announced")
            digest.update(block)
            out.write(block)
    if written != size:
        raise nbt_files.Invalid("truncated download")
    return digest.hexdigest()


def previous_files(catalog, platform=EVO):
    """Asset id -> (asset update time, the release record that holds it), from the previous
    catalog's list for `platform` only: its files were verified for that head unit."""
    cached = {}
    if catalog and catalog.get("schema") == SCHEMA:
        section = catalog if platform == EVO else (catalog.get("platforms") or {}).get(platform)
        for app in section.get("apps", []) if isinstance(section, dict) else []:
            for release in app.get("releases", []):
                for item in release.get("files", []):
                    cached[item.get("asset")] = (item.get("updated"), release)
    return cached


def release_notes(body):
    """What a release's page says before its rule (the release workflows put the lines about
    the signature and the build after it), as plain lines: "### Heading", "- item" or a
    sentence. A page without a rule has no notes."""
    head, rule, _ = (body or "").replace("\r\n", "\n").partition("\n---\n")
    lines = []
    for line in head.split("\n") if rule else []:
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line.strip())  # a link: its text
        line = re.sub(r"^\* ", "- ", line)
        line = re.sub(r"[`*]", "", line).strip()
        if line and not line.startswith("<!--") and all(ord(c) >= 32 and ord(c) != 127 for c in line):
            lines.append(line[:NOTES_LINE])
    return lines[:NOTES_LINES]


def release_assets(entry, release, platform=EVO):
    """The release's files for the catalog on `platform`: NBT Manager's nbt-manager-<version>.nbtr
    (NBT EVO), -x86.nbtr (the NBT) or -entrynav2.nbtr, an application's one .nbt, named
    <name>-x86.nbt for the NBT. Their manifests must name that platform (verify_release)."""
    manager = entry["id"] == "manager"
    suffix = ".nbtr" if manager else ".nbt"
    assets = [a for a in release.get("assets", []) if a.get("name", "").endswith(suffix) and a.get("state") == "uploaded"]
    if manager:  # the release itself
        version = release.get("betaVersion") or release.get("tag_name", "")[1:]
        name = f"nbt-manager-{version}{PLATFORMS[platform]}.nbtr"
        return [a for a in assets if a["name"] == name]

    def named(asset):
        return next((p for p, mark in PLATFORMS.items() if mark and asset["name"].endswith(mark + suffix)), EVO)
    return [a for a in assets if named(a) == platform]


def verify_release(entry, release, keys, cached, work, platform=EVO):
    """The catalog record of one GitHub release, or None when it has no file for the catalog on
    `platform`. A file whose manifest names another platform is refused."""
    manager = entry["id"] == "manager"
    suffix = ".nbtr" if manager else ".nbt"
    assets = release_assets(entry, release, platform)
    if len(assets) != 1:
        return None
    hit = [cached.get(a["id"]) for a in assets]
    if (all(h and h[0] == a["updated_at"] for h, a in zip(hit, assets)) and len({id(h[1]) for h in hit}) == 1
            and len(hit[0][1].get("files", [])) == len(assets) and "uses" in hit[0][1]
            and all("format" in item for item in hit[0][1]["files"])):
        record = dict(hit[0][1])
    else:
        files = []
        for asset in assets:
            target = Path(work, f"{asset['id']}{suffix}")
            digest = download(asset, target)
            info = (nbt_files.read_release(target, keys / "manager-public.pem") if manager
                    else nbt_files.read_package(target, keys / "apps-public.pem"))
            if info["app"] != entry["id"]:
                raise nbt_files.Invalid(f"package is {info['app']}, not {entry['id']}")
            if info["platform"] != platform:
                raise nbt_files.Invalid(f"{asset['name']} is for {info['platform']}, not {platform}")
            target.unlink()
            item = {"name": asset["name"], "url": asset["browser_download_url"], "size": asset["size"],
                    "sha256": digest, "asset": asset["id"], "updated": asset["updated_at"],
                    "version": info["version"], "sequence": info["sequence"],
                    "format": info["format"]}  # what the car must read (/v1/manager formats)
            files.append((info, item))
        files.sort(key=lambda pair: int(pair[0]["sequence"]), reverse=True)
        main = files[0][0]
        record = {"version": main["version"], "sequence": main["sequence"], "compat": main["compat"],
                  "bridge": main.get("bridge"), "properties": main.get("properties", []),
                  "text": main.get("text", []), "uses": main.get("uses"), "files": [item for _, item in files]}
    record.update(prerelease=bool(release.get("prerelease")), date=release.get("published_at"),
                  page=release.get("html_url"), notes=release_notes(release.get("body")))
    return record


def delta_assets(item, release):
    """The patches published for a release's file `item`: (the version each is made from, asset),
    None for the whole release compressed. Named <file>-from-<version>.nbtd and <file>-whole.nbtd."""
    stem = item["name"].rpartition(".")[0]
    found = []
    for asset in release.get("assets", []):
        name = asset.get("name", "")
        if asset.get("state") != "uploaded" or not name.startswith(stem + "-") or not name.endswith(".nbtd"):
            continue
        kind = name[len(stem) + 1:-len(".nbtd")]
        if kind == "whole":
            found.append((None, asset))
        elif kind.startswith("from-") and TAG.fullmatch("v" + kind[5:]):
            found.append((kind[5:], asset))
    # The newest versions first: the ones most cars have.
    return sorted(found, key=lambda d: tag_version("v" + d[0], None) if d[0] else (1000,), reverse=True)[:DELTAS]


def list_deltas(entry, release, record, keys, known, work, log):
    """Puts on `record` its patches: `from` (absent: any version), size and SHA-256. The address is
    the full file's, with the name delta_assets reads: the list stays small. `known`: the patches
    the previous catalog lists for the same file; one whose bytes GitHub says are the same is kept."""
    manager = entry["id"] == "manager"
    deltas = []
    for item in record["files"][:1]:
        for base, asset in delta_assets(item, release):
            listed = known.get(base)
            if listed and listed["size"] == asset["size"] and asset.get("digest") == "sha256:" + listed["sha256"]:
                deltas.append(listed)
                continue
            target = Path(work, f"{asset['id']}.nbtd")
            try:
                digest = download(asset, target)
                whole = nbt_files.read_patch(target, keys / ("manager-public.pem" if manager else "apps-public.pem"),
                                             entry["id"], item["version"])
                if whole != (base is None):
                    raise nbt_files.Invalid("made from another version than its name says")
            except (nbt_files.Invalid, OSError) as error:
                log(f"::warning::{entry['repo']} {asset['name']}: left out ({error})")
                continue
            finally:
                target.unlink(missing_ok=True)
            deltas.append({**({"from": base} if base else {}), "size": asset["size"], "sha256": digest})
    if deltas:
        record["deltas"] = deltas


def previous_deltas(catalog, platform=EVO):
    """The full file's asset id -> its patches by the version they are made from, as published."""
    known = {}
    if catalog and catalog.get("schema") == SCHEMA:
        section = catalog if platform == EVO else (catalog.get("platforms") or {}).get(platform)
        for app in section.get("apps", []) if isinstance(section, dict) else []:
            for release in app.get("releases", []):
                for item in release.get("files", []):
                    known[item.get("asset")] = {d.get("from"): d for d in release.get("deltas", [])}
    return known


def make_room(catalog, log):
    """Leaves patches out, the oldest versions' first, while the published file is over CATALOG_MAX."""
    records = [r for section in (catalog, *catalog["platforms"].values()) for a in section["apps"] for r in a["releases"]]
    keep = DELTAS
    while len(json.dumps(catalog, separators=(",", ":"))) > CATALOG_MAX and keep:
        keep = keep // 2
        log(f"::warning::catalog over {CATALOG_MAX} bytes: at most {keep} patches per release")
        for record in records:
            if "deltas" in record:
                # The whole release, listed first, serves every version.
                record["deltas"] = record["deltas"][:keep]
                if not keep:
                    del record["deltas"]


def platform_entry(entry, platform):
    """apps.json's entry as listed for another head unit: that platform's withdrawn versions
    and summary."""
    extra = entry["platforms"][platform]
    return {**entry, "beta": extra.get("beta"), "withdrawn": extra.get("withdrawn", []), "summary": extra.get("summary", entry["summary"])}


def runner_entry(entry, platform, evo):
    """The application on a head unit that takes NBT EVO's files: `evo`, NBT EVO's catalog
    entry, with the releases nbt-runner runs, from `since` on."""
    extra = entry["platforms"][platform]
    since = tag_version(f"v{extra.get('since', '0.0.0')}", entry["id"])
    return {**evo, "summary": extra.get("summary", entry["summary"]),
            "releases": [r for r in evo["releases"]
                         if "runner" in (r.get("uses") or []) and r["version"] not in extra.get("withdrawn", [])
                         and (tag_version(f"v{r['version']}", entry["id"]) or (0, 0, 0)) >= since]}


def catalog_entry(entry, keys, token, cached, work, log, icons=None, platform=EVO, found=None,
                  patches=None):
    """The application's newest verified releases for `platform`, newest first, at most KEEP:
    the stable ones, and the pre-releases newer than the newest stable one (the phone can go
    back to any). The newest stable release stays however many pre-releases came after it:
    betas are the phone's opt-in, and a phone without them installs that one. `found`: the
    repository's releases, when already read. A release without a file for `platform` is
    passed over without counting as an attempt. `patches`: previous_deltas."""
    chosen, origins = [], {}
    attempts = 0
    # A community application's source repository, per release record: its owner is the developer.
    community, sources = entry["repo"] == catalog_icons.COMMUNITY, {}
    if found is None:
        found = releases(entry["repo"], token, entry["id"])
    # A platform test tag is outside the normal versioned release workflow.
    beta = entry.get("beta")
    if beta and beta["version"] not in entry.get("withdrawn", []):
        try:
            test = get_json(f"{API}/repos/{entry['repo']}/releases/tags/{beta['tag']}", token)
            if test.get("tag_name") == beta["tag"] and test.get("prerelease") and not test.get("draft"):
                found = [dict(test, betaVersion=beta["version"]), *found]
        except OSError as error:
            log(f"::warning::{entry['repo']} beta unavailable ({error})")
    for release in found:
        stable = any(not r["prerelease"] for r in chosen)
        if attempts == ATTEMPTS or (stable and len(chosen) >= KEEP):
            break
        if release["tag_name"][1:] in entry.get("withdrawn", []) or (
                release.get("prerelease") and (stable or len(chosen) >= KEEP)):
            continue
        if not release_assets(entry, release, platform):
            continue
        attempts += 1
        try:
            record = verify_release(entry, release, keys, cached, work, platform)
        except (nbt_files.Invalid, OSError) as error:
            log(f"::warning::{entry['repo']} {release['tag_name']}: left out ({error})")
            continue
        if record is not None:
            if "betaVersion" in release and record["version"] != release["betaVersion"]:
                log(f"::warning::{entry['repo']} beta version mismatch")
                continue
            # Keep artwork matched to the release ref even when package verification was cached.
            record.pop("icon", None)
            record.pop("iconSha256", None)
            origin = None
            if community:
                # apps/<id>.json at the release tag: the reviewed repository and commit.
                try:
                    origin = catalog_icons.repository_ref(entry, release, request)
                    sources[id(record)] = origin[0]
                except (OSError, ValueError) as error:
                    log(f"::warning::{entry['repo']} {release['tag_name']}: source unavailable ({error})")
            try:
                artwork = None if community and not origin else catalog_icons.copy(
                    entry, release, icons, request, token, origin)
                if artwork:
                    record.update(artwork)
            except (OSError, ValueError) as error:
                log(f"::warning::{entry['repo']} {release['tag_name']}: icon unavailable ({error})")
            chosen.append(record)
            origins[id(record)] = release
    if beta:
        chosen.sort(key=lambda r: int(r["sequence"]), reverse=True)
    while len(chosen) > KEEP:
        del chosen[max(i for i, r in enumerate(chosen) if r["prerelease"])]
    stable = [int(r["sequence"]) for r in chosen if not r["prerelease"]]
    chosen = [r for r in chosen if not r["prerelease"] or not stable or int(r["sequence"]) > max(stable)]
    # The releases a phone offers as an update, the newest and the newest stable one, have their patches.
    offered = {id(r) for r in (*chosen[:1], *[r for r in chosen if not r["prerelease"]][:1])}
    for record in chosen:
        record.pop("deltas", None)
        if id(record) in offered:
            known = (patches or {}).get(record["files"][0]["asset"], {})
            list_deltas(entry, origins[id(record)], record, keys, known, work, log)
    out = {k: entry[k] for k in ("id", "name", "summary", "repo", "license", "category")}
    # Who makes a community application: the newest listed release's source repository (the
    # phone shows its owner as the developer, and its issues as where problems go).
    source = next((sources[id(r)] for r in chosen if id(r) in sources), None)
    if source:
        out["source"] = source
    artwork = next((r for r in chosen if r.get("icon")), {})
    out["icon"] = artwork.get("icon", entry.get("icon"))
    if artwork:
        out["iconSha256"] = artwork["iconSha256"]
    # For the landing page; the phone app shows `title` and `cover` on the application's page.
    out["title"] = entry.get("title")
    out["cover"] = entry.get("cover")
    out["guide"] = entry.get("guide")
    out["featured"] = entry.get("featured", False)
    out["releases"] = chosen
    return out


def build(apps_path, keys, token, previous=None, log=print, play=None, testflight=None, icons=None):
    cached = {platform: previous_files(previous, platform) for platform in PLATFORMS}
    patches = {platform: previous_deltas(previous, platform) for platform in PLATFORMS}
    others = {platform: [] for platform in PLATFORMS if platform != EVO}
    crash_intake = load_crash_intake(apps_path)
    phone, phone_next = choose_phone(load_phone(apps_path), previous, play, time.time())
    ios = choose_ios(previous, testflight)
    apps = []
    config = json.loads(Path(apps_path).read_text(encoding="utf-8")).get("installer")
    with tempfile.TemporaryDirectory() as work:
        cores = installer_cores.catalog(config, token, work, releases, download, log,
                                        (previous or {}).get("installerCore"))
        for entry in load_allowlist(apps_path):
            found = releases(entry["repo"], token, entry["id"])
            cover = Path(apps_path).parent / "site" / (entry.get("cover") or "")
            for platform in (EVO, *entry.get("platforms", {})):
                if platform in RUNNER_PLATFORMS and entry["id"] != "manager":
                    app = runner_entry(entry, platform, apps[-1])
                else:
                    listed = entry if platform == EVO else platform_entry(entry, platform)
                    app = catalog_entry(listed, Path(keys), token, cached[platform], work, log, icons, platform, found,
                                        patches[platform])
                if entry.get("cover") and cover.is_file():
                    # The phone shows the capture on the application's page, checked against this.
                    app["coverSha256"] = hashlib.sha256(cover.read_bytes()).hexdigest()
                (apps if platform == EVO else others[platform]).append(app)
                log(f"{entry['id']}" + ("" if platform == EVO else f" ({platform})") + ": "
                    + (", ".join(r["version"] for r in app["releases"]) or "no release"))
    out = {"schema": SCHEMA, "generated": stamp(time.time()), "apps": apps,
           "platforms": {platform: {"apps": listed} for platform, listed in others.items()}}
    if config is not None:
        out["installerCore"] = cores
    if crash_intake is not None:
        out["crashIntake"] = crash_intake
    if phone is not None:
        out["phone"] = phone
    if phone_next is not None:
        out["phoneNext"] = phone_next
    if ios is not None:
        out["ios"] = ios
    make_room(out, log)
    return out


def load_previous(source, token):
    if not source:
        return None
    try:
        if re.match(r"https://", source):
            with request(source, token, "application/json") as response:
                return json.load(response)
        return json.loads(Path(source).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"previous catalog not read ({error}); verifying every file")
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apps", default="apps.json", type=Path)
    parser.add_argument("--keys", required=True, type=Path, help="folder with apps-public.pem and manager-public.pem")
    parser.add_argument("--previous", help="the published catalog (URL or file), to skip files it verified")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    token = os.environ.get("GITHUB_TOKEN")
    play, said = play_build.lookup()
    print(said)
    testflight, said = testflight_build.lookup()
    print(said)
    catalog = build(args.apps, args.keys, token, load_previous(args.previous, token), play=play,
                    testflight=testflight, icons=args.output.parent / "icons")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(catalog, indent=1, ensure_ascii=True) + "\n", encoding="ascii")


if __name__ == "__main__":
    main()
