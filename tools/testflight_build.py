#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""The phone app's newest iPhone build that TestFlight gives external testers (the public
link), for the catalog's `ios`: its build number and state from the App Store Connect API
(read only), its version and runtime from Expo's list of builds. Apple says when a build passed
Beta App Review and reached the testers, so no hold is needed. Needs ASC_KEY_ID, ASC_ISSUER_ID
and ASC_PRIVATE_KEY (an App Store Connect API key, its .p8 text) and EXPO_TOKEN; without them,
nothing is asked."""

import json
import os
import subprocess
import tempfile
import time
import urllib.parse

import play_build

BUNDLE = "org.nbtfoundry.manager"
ASC = "https://api.appstoreconnect.apple.com/v1"
# Builds external testers can install (Beta App Review passed, in an external group).
TESTING = "IN_BETA_TESTING"


def raw_signature(der):
    """An ECDSA signature from openssl (DER: SEQUENCE of r and s) as JWT's ES256 wants it: r || s,
    32 bytes each."""
    if len(der) < 8 or der[0] != 0x30:
        raise ValueError("not a DER signature")
    at = 2 if der[1] < 0x80 else 2 + (der[1] & 0x7F)
    out = b""
    for _ in range(2):
        if der[at] != 0x02:
            raise ValueError("not a DER integer")
        size = der[at + 1]
        value = der[at + 2:at + 2 + size].lstrip(b"\0")
        if len(value) > 32:
            raise ValueError("not a P-256 signature")
        out += value.rjust(32, b"\0")
        at += 2 + size
    return out


def asc_token(key_id, issuer, private_key, now=None):
    """A 10-minute App Store Connect API token (ES256 JWT, signed with openssl)."""
    now = int(time.time()) if now is None else now
    head = play_build.b64(json.dumps({"alg": "ES256", "kid": key_id, "typ": "JWT"}).encode())
    claims = play_build.b64(json.dumps({"iss": issuer, "iat": now, "exp": now + 600,
                                        "aud": "appstoreconnect-v1"}).encode())
    with tempfile.NamedTemporaryFile("w", suffix=".p8") as key:
        key.write(private_key)
        key.flush()
        der = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key.name], input=head + b"." + claims,
                             capture_output=True, check=True).stdout
    return (head + b"." + claims + b"." + play_build.b64(raw_signature(der))).decode()


def in_testing(answer):
    """The highest build number among `answer`'s builds that external testers get, or None.
    `answer` is /v1/builds with buildBetaDetail included."""
    states = {item.get("id"): (item.get("attributes") or {}).get("externalBuildState")
              for item in answer.get("included") or [] if item.get("type") == "buildBetaDetails"}
    numbers = []
    for build in answer.get("data") or []:
        detail = (((build.get("relationships") or {}).get("buildBetaDetail") or {}).get("data") or {}).get("id")
        number = str((build.get("attributes") or {}).get("version") or "")
        if states.get(detail) == TESTING and number.isdigit() and 0 < int(number) < 2**31:
            numbers.append(int(number))
    return max(numbers) if numbers else None


def asc_builds(token):
    auth = {"Authorization": f"Bearer {token}"}
    apps = play_build.call(f"{ASC}/apps?" + urllib.parse.urlencode({"filter[bundleId]": BUNDLE, "fields[apps]": "bundleId"}),
                           None, auth)["data"]
    app = next(a["id"] for a in apps if (a.get("attributes") or {}).get("bundleId") == BUNDLE)
    query = urllib.parse.urlencode({
        "filter[app]": app, "filter[expired]": "false", "filter[processingState]": "VALID",
        "filter[preReleaseVersion.platform]": "IOS", "sort": "-uploadedDate", "limit": "20",
        "include": "buildBetaDetail", "fields[builds]": "version,buildBetaDetail",
        "fields[buildBetaDetails]": "externalBuildState"})
    return play_build.call(f"{ASC}/builds?{query}", None, auth)


def lookup(env=os.environ):
    """(build or None, what happened, for the log). Never raises."""
    key_id, issuer, key, expo = (env.get(name) for name in ("ASC_KEY_ID", "ASC_ISSUER_ID", "ASC_PRIVATE_KEY", "EXPO_TOKEN"))
    if not key_id or not issuer or not key or not expo:
        return None, "TestFlight not asked (no ASC_KEY_ID, ASC_ISSUER_ID, ASC_PRIVATE_KEY or EXPO_TOKEN)"
    try:
        number = in_testing(asc_builds(asc_token(key_id, issuer, key)))
        if number is None:
            return None, "TestFlight gives external testers no build"
        build = play_build.described(play_build.expo_builds(expo, "IOS"), number)
        if build is None:
            return None, f"TestFlight gives external testers {number}, unknown to Expo"
        return build, f"TestFlight gives external testers {number} ({build['version']}, {build['runtime']})"
    except Exception as error:  # noqa: BLE001 - the catalog is built without it
        detail = getattr(error, "code", None)
        return None, f"TestFlight not read ({type(error).__name__}{f' {detail}' if detail else ''})"
