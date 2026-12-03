#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""The phone app's newest build that Google Play serves, for the catalog's `phone`: its
version code from the Play Developer API (read only: an edit is opened, read and deleted,
never committed), its version and runtime from Expo's list of builds. Needs
PLAY_SERVICE_ACCOUNT (the service account's JSON key) and EXPO_TOKEN (an Expo robot
token that can read the project); without them, nothing is asked."""

import base64
import json
import os
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

PACKAGE = "org.nbtfoundry.manager"
EXPO_PROJECT = "c0c9d77a-d148-42f4-a01d-a84b3fee17c8"
PLAY = f"https://androidpublisher.googleapis.com/androidpublisher/v3/applications/{PACKAGE}"
EXPO = "https://api.expo.dev/graphql"
AGENT = "nbtfoundry-catalog"
# The widest track first: a build there reaches every phone from the store.
TRACKS = ("production", "beta", "alpha")
LIVE = {"completed", "inProgress"}
BUILDS = """query($app: String!) { app { byId(appId: $app) {
  builds(offset: 0, limit: 50, filter: {platform: PLATFORM, status: FINISHED}) {
    appBuildVersion appVersion runtime { version } } } } }"""


def served(tracks):
    """(track, version code) of the newest build on the widest track that serves one."""
    releases = {t.get("track"): t.get("releases") or [] for t in tracks}
    for track in TRACKS:
        codes = [int(code) for release in releases.get(track, []) if release.get("status") in LIVE
                 for code in release.get("versionCodes") or [] if str(code).isdigit()]
        if codes:
            return track, max(codes)
    return None


def described(builds, code):
    """{version, build, runtime} of version code `code` in Expo's list, or None."""
    for build in builds:
        if build.get("appBuildVersion") == str(code):
            return {"version": build.get("appVersion"), "build": code,
                    "runtime": (build.get("runtime") or {}).get("version")}
    return None


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def call(url, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as response:
        raw = response.read()
    return json.loads(raw) if raw else None


def play_token(account):
    """An access token for the Play Developer API (OAuth JWT grant, signed with openssl)."""
    now = int(time.time())
    head = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = b64(json.dumps({"iss": account["client_email"], "aud": account["token_uri"], "iat": now,
                             "exp": now + 600, "scope": "https://www.googleapis.com/auth/androidpublisher"}).encode())
    with tempfile.NamedTemporaryFile("w", suffix=".pem") as key:
        key.write(account["private_key"])
        key.flush()
        signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key.name], input=head + b"." + claims,
                                   capture_output=True, check=True).stdout
    grant = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                    "assertion": (head + b"." + claims + b"." + b64(signature)).decode()})
    return call(account["token_uri"], grant.encode())["access_token"]


def play_tracks(token):
    auth = {"Authorization": f"Bearer {token}"}
    edit = call(f"{PLAY}/edits", b"", auth, "POST")["id"]
    try:
        return call(f"{PLAY}/edits/{edit}/tracks", None, auth)["tracks"]
    finally:
        call(f"{PLAY}/edits/{edit}", None, auth, "DELETE")


def expo_builds(token, platform="ANDROID"):
    """Expo's newest finished builds of `platform` (ANDROID or IOS)."""
    query = BUILDS.replace("PLATFORM", {"ANDROID": "ANDROID", "IOS": "IOS"}[platform])
    body = json.dumps({"query": query, "variables": {"app": EXPO_PROJECT}}).encode()
    answer = call(EXPO, body, {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return answer["data"]["app"]["byId"]["builds"]


def lookup(env=os.environ):
    """(build or None, what happened, for the log). Never raises."""
    account, expo = env.get("PLAY_SERVICE_ACCOUNT"), env.get("EXPO_TOKEN")
    if not account or not expo:
        return None, "Google Play not asked (no PLAY_SERVICE_ACCOUNT or EXPO_TOKEN)"
    try:
        found = served(play_tracks(play_token(json.loads(account))))
        if found is None:
            return None, "Google Play serves no build"
        track, code = found
        build = described(expo_builds(expo), code)
        if build is None:
            return None, f"Google Play {track} serves {code}, unknown to Expo"
        return build, f"Google Play {track} serves {code} ({build['version']}, {build['runtime']})"
    except Exception as error:  # noqa: BLE001 - the catalog is built without it
        detail = getattr(error, "code", None)
        return None, f"Google Play not read ({type(error).__name__}{f' {detail}' if detail else ''})"
