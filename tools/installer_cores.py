# SPDX-License-Identifier: MPL-2.0
"""Verify installer release cores and retain a stable/beta choice for each host version."""
from pathlib import Path
import core_files
import nbt_files

PUBLIC_KEY = Path(__file__).resolve().parents[1] / "keys/installer-core-public.pem"

def retain(records):
    required, betas = [], []
    for host in sorted({r["host"] for r in records}):
        group = sorted((r for r in records if r["host"] == host), key=lambda r: r["sequence"], reverse=True)
        stable = next((r for r in group if not r["prerelease"]), None)
        primary = stable or group[0]
        required.append(primary)
        betas.extend(r for r in group if r is not primary and r["prerelease"]
                     and (not stable or r["sequence"] > stable["sequence"]))
    # Match the phone's bounded parser without evicting an entire native host.
    newest_betas = sorted(betas, key=lambda r: r["sequence"], reverse=True)
    return sorted(required + newest_betas[:64-len(required)], key=lambda r: r["sequence"], reverse=True)

def catalog(config, token, work, releases, download, log, previous=None):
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
    # The release API is bounded. Keep older interfaces from the previous
    # catalog, re-downloading and re-verifying each retained package.
    known = {(r["host"], r["sequence"]) for r in records}
    for old in previous[:64] if isinstance(previous, list) else []:
        if not isinstance(old, dict):
            continue
        target = None
        try:
            if type(old.get("host")) is not int or not 1 <= old["host"] <= 16:
                continue
            version = old["version"]
            expected_sequence = core_files.sequence(version)
            if version in withdrawn or (old["host"], expected_sequence) in known:
                continue
            url = f"https://github.com/NBTFoundry/installer/releases/download/v{version}/nbt-installer-core-{version}.nbtc"
            if (old.get("url") != url or type(old.get("size")) is not int
                    or not 401 <= old["size"] <= core_files.MAX or type(old.get("prerelease")) is not bool):
                continue
            target = Path(work, f"retained-core-{version}.nbtc")
            digest = download({"browser_download_url": url, "size": old["size"]}, target)
            info = core_files.read_core(target, PUBLIC_KEY)
            if (info != {"version": version, "sequence": expected_sequence, "host": old["host"]}
                    or old.get("sequence") != expected_sequence or digest != old.get("sha256")):
                raise ValueError("retained core metadata changed")
            records.append({**info, "prerelease": old["prerelease"], "url": url, "size": old["size"], "sha256": digest})
        except (KeyError, TypeError, ValueError, nbt_files.Invalid, OSError) as error:
            log(f"::warning::retained installer core left out ({error})")
        finally:
            if target is not None:
                target.unlink(missing_ok=True)
    return retain(records)
