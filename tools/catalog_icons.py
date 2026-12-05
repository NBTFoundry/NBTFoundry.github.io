# SPDX-License-Identifier: MPL-2.0
"""Copy app-owned PNGs from the release's repository ref, never from .nbt files."""
import hashlib
from pathlib import Path
import re
import urllib.error
import urllib.parse

SOURCE = re.compile(r"release/[A-Za-z0-9_+-][A-Za-z0-9._+-]{0,63}\.png\Z")
PATH = re.compile(r"icons/[a-z0-9_-]{1,48}-[0-9a-f]{64}\.png\Z")
MAX = 128 * 1024
HEADER = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000100000001000806000000")


def copy(entry, release, directory, request, token=None):
    source = entry.get("iconSource")
    if not source or directory is None:
        return None
    if not SOURCE.fullmatch(source):
        raise ValueError("bad repository icon path")
    ref = urllib.parse.quote(release["tag_name"], safe="")
    url = f"https://raw.githubusercontent.com/{entry['repo']}/{ref}/{source}"
    try:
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
