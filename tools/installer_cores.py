# SPDX-License-Identifier: MPL-2.0
"""Verify installer release cores and retain a stable/beta choice for each host version."""
from pathlib import Path
import core_files
import nbt_files

PUBLIC_KEY = Path(__file__).resolve().parents[1] / "keys/installer-core-public.pem"

def retain(records):
    out = []
    for host in sorted({r["host"] for r in records}):
        group = sorted((r for r in records if r["host"] == host), key=lambda r: r["sequence"], reverse=True)
        stable = next((r for r in group if not r["prerelease"]), None)
        if stable:
            out.append(stable)
        out.extend(r for r in group if r["prerelease"] and (not stable or r["sequence"] > stable["sequence"]))
    return sorted(out, key=lambda r: r["sequence"], reverse=True)

def catalog(config, token, work, releases, download, log):
    if config is None:
        return []
    if not isinstance(config, dict) or set(config) - {"repo", "withdrawn"} or config.get("repo") != "NBTFoundry/installer":
        raise ValueError("invalid installer catalog config")
    withdrawn = config.get("withdrawn", [])
    if not isinstance(withdrawn, list) or not all(isinstance(v, str) for v in withdrawn):
        raise ValueError("invalid withdrawn installer versions")
    records = []
    for release in releases(config["repo"], token)[:64]:
        tag = release.get("tag_name", "")
        version = tag[1:] if tag.startswith("v") else ""
        if version in withdrawn:
            continue
        assets = [a for a in release.get("assets", []) if a.get("name") == f"nbt-installer-core-{version}.nbtc" and a.get("state") == "uploaded"]
        if len(assets) != 1:
            continue
        asset = assets[0]
        expected = f"https://github.com/NBTFoundry/installer/releases/download/{tag}/{asset['name']}"
        if asset.get("browser_download_url") != expected or not isinstance(asset.get("size"), int) or not 401 <= asset["size"] <= core_files.MAX:
            continue
        target = Path(work, f"core-{asset['id']}.nbtc")
        try:
            digest = download(asset, target)
            info = core_files.read_core(target, PUBLIC_KEY)
            if info["version"] != version:
                raise ValueError("core version does not match release tag")
            records.append({**info, "prerelease": bool(release.get("prerelease")), "url": expected,
                            "size": asset["size"], "sha256": digest})
        except (ValueError, nbt_files.Invalid, OSError) as error:
            log(f"::warning::installer {tag}: left out ({error})")
        finally:
            target.unlink(missing_ok=True)
    return retain(records)
