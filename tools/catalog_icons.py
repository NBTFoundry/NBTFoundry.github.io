# SPDX-License-Identifier: MPL-2.0
"""Copy app-owned PNGs from the release's repository ref, never from .nbt files."""
import hashlib
import json
from pathlib import Path
import re
import urllib.error
import urllib.parse

SOURCE = re.compile(r"release/(?:icons/)?[A-Za-z0-9_+-][A-Za-z0-9._+-]{0,63}\.png\Z")
PATH = re.compile(r"icons/[a-z0-9_-]{1,48}-[0-9a-f]{64}\.png\Z")
MAX = 128 * 1024
HEADER = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000100000001000806000000")
COMMUNITY = "NBTFoundry/community-apps"
REPOSITORY = re.compile(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}\Z")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")


def repository_ref(entry, release, request):
    """Community release tags pin the reviewed source through apps/<id>.json."""
    ref = urllib.parse.quote(release["tag_name"], safe="")
    if entry["repo"] != COMMUNITY:
        return entry["repo"], ref
    url = f"https://raw.githubusercontent.com/{COMMUNITY}/{ref}/apps/{entry['id']}.json"
    with request(url, None, "application/json") as response:
        data = response.read(8193)
    if len(data) > 8192:
        raise ValueError("community source entry exceeds 8 KiB")
    source = json.loads(data)
    if not isinstance(source, dict):
        raise ValueError("community source entry must be an object")
    repository, commit = source.get("repository"), source.get("commit")
    if (not isinstance(repository, str) or not REPOSITORY.fullmatch(repository)
            or not isinstance(commit, str) or not COMMIT.fullmatch(commit)
            or release["tag_name"] != f"{entry['id']}-v{source.get('version')}"):
        raise ValueError("community source entry must match the released version and pin a repository commit")
    return repository, commit


def copy(entry, release, directory, request, token=None, origin=None):
    """`origin`: (repository, ref) when the caller already resolved repository_ref."""
    source = entry.get("iconSource")
    if not source or directory is None:
        return None
    if not SOURCE.fullmatch(source):
        raise ValueError("bad repository icon path")
    try:
        repository, ref = origin or repository_ref(entry, release, request)
        url = f"https://raw.githubusercontent.com/{repository}/{ref}/{source}"
        with request(url, None, "image/png") as response:
            data = response.read(MAX + 1)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 404:
            return None  # Older releases predate app-owned artwork.
        raise
    if not len(HEADER) < len(data) <= MAX or not data.startswith(HEADER):
        raise ValueError("repository icon must be a 256x256 RGBA PNG of at most 128 KiB")
    digest = hashlib.sha256(data).hexdigest()
    name = f"{entry['id']}-{digest}.png"
    Path(directory).mkdir(parents=True, exist_ok=True)
    Path(directory, name).write_bytes(data)
    return {"icon": "icons/" + name, "iconSha256": digest}
