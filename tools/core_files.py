# SPDX-License-Identifier: MPL-2.0
"""Independent bounded reader for NBTCORE1 phone action packages."""
import hashlib
import re
import struct
from pathlib import Path
import nbt_files
MAX = 2 * 1024 * 1024
ORDER = ("version", "sequence", "platform", "host", "size", "sha256")

def sequence(version):
    if not re.fullmatch(r"(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})", version):
        raise ValueError("invalid version")
    a, b, c = map(int, version.split("."))
    value = a*1000000 + b*1000 + c
    if value == 0:
        raise ValueError("invalid sequence")
    return value

def read_core(path, public):
    # File size and read bound both apply, even if a file changes while being read.
    with Path(path).open("rb") as stream:
        data = stream.read(MAX + 1)
    if not 401 <= len(data) <= MAX or data[:8] != b"NBTCORE1":
        raise ValueError("invalid core header")
    size, sigsize = struct.unpack(">II", data[8:16])
    end, start = 16 + size, 16 + size + sigsize
    if not 1 <= size <= 4096 or sigsize != 384 or start >= len(data):
        raise ValueError("invalid core lengths")
    text = data[16:end].decode("ascii")
    if not text.endswith("\n") or any(c != "\n" and not " " <= c <= "~" for c in text):
        raise ValueError("invalid core manifest")
    lines = text[:-1].split("\n")
    if len(lines) != len(ORDER) or any(not line.startswith(name + "=") for line, name in zip(lines, ORDER)):
        raise ValueError("invalid core fields")
    fields = {name: line[len(name)+1:] for name, line in zip(ORDER, lines)}
    if (fields["sequence"] != str(sequence(fields["version"])) or fields["platform"] != "phone-js"
            or fields["host"] not in map(str, range(1, 17)) or fields["size"] != str(len(data)-start)
            or fields["sha256"] != hashlib.sha256(data[start:]).hexdigest()):
        raise ValueError("invalid core metadata or digest")
    source = data[start:].decode("utf-8", errors="strict")
    if "\0" in source:
        raise ValueError("invalid core source")
    nbt_files._verify_signature(data[:end], data[end:start], public)
    return {"version": fields["version"], "sequence": int(fields["sequence"]), "host": int(fields["host"])}
