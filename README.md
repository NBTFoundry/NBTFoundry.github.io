<!-- SPDX-License-Identifier: MPL-2.0 -->
# nbtfoundry.github.io

The landing page and the application catalog the phone app reads:
<https://nbtfoundry.github.io/catalog.json>.

- `apps.json`: the reviewed list of applications.
- `tools/build_catalog.py`: each app's newest releases (stable ones and newer pre-releases, the
  phone app can go back to any), every file verified against the manager's `release/*.pem`
  (`tools/nbt_files.py`).
- `site/`: the landing page. `site/apps.js` reads `catalog.json` in the browser and renders the
  application cards (the featured ones first, then every application folded under its category,
  tools then games, the released ones before the betas, then A to Z), NBT Manager's release (and the
  NBT's, from `platforms`) and the update date: the same file as the phone app.
- `i18n/`: translations for the website, one `<code>.json` per language. `tools/i18n_site.py`
  builds static HTML pages for English at the root and each language under `/<lang>/`, plus
  `sitemap.xml`. `site/lang.js` drives the header language picker and prompts non-English visitors
  in their own language to switch.
- `tools/share-card.html`: the link preview, `site/assets/share.png` (the command is in the file).
- `tools/phone_car.py`: the phone beside the car's screen (`theme-*.webp`, `phone-install.mp4`),
  from the phone app's and the manager's captures. A moving capture is a `<video data-clip>` with a
  poster: `site/clips.js` plays it while it is in sight, and never with reduced motion.
- `tools/hero_clips.sh`: the hero's Gauges, Engine and Doom clips, from the applications' desktop
  builds (`../nf-gauges`, `../nf-doom`).
- `tools/render_site.py`: `site/` plus `i18n/` and `catalog.json`.
- `.github/workflows/pages.yml`: on push, after each release (the release workflows of the manager
  and the applications start it: `NBTFoundry/manager`, `.github/actions/update-catalog`), every 30
  minutes and by hand. GitHub pauses the schedule after 60 days without a commit here: re-enable
  it under Actions.

## Adding an application

Add an entry to `apps.json`:

| Field | |
| --- | --- |
| `id` | The package's app id (`--app`); a release whose package has another id is left out |
| `repo` | `owner/name`; releases tagged `vX.Y.Z`, one `.nbt` each (the manager's `app-release.yml`), or `<id>-vX.Y.Z` in `NBTFoundry/community-apps` |
| `name`, `summary`, `license`, `category` | Shown as is (`category`: `game`, `emulator`, `tool`, `system`) |
| `title` | Optional, what the app gives ("PlayStation games"): the card's title, `name` under it |
| `icon` | Optional, `icons/<name>.svg` (or `.png`, `.webp`) in `site/` |
| `iconSource` | Optional, `release/<name>.png` or `release/icons/<name>.png` in the app source repository; copied for each release |
| `cover` | Optional, `screens/<name>.webp` (or `.png`) in `site/`, 8:3: a featured card's capture, and in the phone app the application's screenshot (`.webp` only, at most 400 KB) |
| `guide` | Optional, `<name>.html` in `site/`: the application's page on this site, where its card leads |
| `featured` | Optional, `true`: a large card before the others, in `apps.json` order |
| `withdrawn` | Optional, versions never to list |
| `platforms` | Optional, the other head units it is listed for: `{"qnx6.5-x86": {}}` (the NBT), `{"linux3.12-armv7hf": {"since": "1.4.2"}}` (the EntryNav2, from the first version that runs there), each with optional `withdrawn`, `summary` and `beta` fields. A separate test release such as `{"tag":"nbt-test-1","version":"0.12.3-aa1"}` must be a published prerelease in the app repository with the matching signed version |

A release's file for NBT EVO is `nbt-manager-<version>.nbtr` or the application's one `.nbt`; for
the NBT, `nbt-manager-<version>-x86.nbtr` or `<name>-x86.nbt`. Each file's manifest must
name that head unit's platform (`qnx6.5-armv7le`, `qnx6.5-x86`), or the release is left out.
The EntryNav2 has its own manager, `nbt-manager-<version>-entrynav2.nbtr`
(`linux3.12-armv7hf`), and takes NBT EVO's application files: its list holds those
that use the capability `runner`, from `since` on.

## Local

```sh
python3 -I -m unittest discover -s tests
GITHUB_TOKEN=$(gh auth token) python3 -I tools/build_catalog.py --keys ../manager/release --output out/catalog.json
python3 -I tools/render_site.py --catalog out/catalog.json --output _site
```

## Catalog

`schema` 1. Optional `crashIntake`: HTTPS intake base URL for scrubbed car crash reports (no trailing slash). Optional `phone`: the phone app's newest build on Google Play, `version`, `build` (its version code) and `runtime` (`plugins/runtimeVersion.js` of that build); a phone on another runtime offers to open the store. The Pages run finds it by itself (`tools/play_build.py`: the newest build on the widest Google Play track that serves one, its runtime from Expo; secrets `PLAY_SERVICE_ACCOUNT` and `EXPO_TOKEN`) and offers it 3 hours after first seeing it (it may still be in review), waiting in `phoneNext` with `seen` meanwhile (phones offer it themselves once the 3 hours have passed, and a later run offers it even when a newer build has come since, which then waits its own 12 hours); it never goes back to an older build. `phone` in `apps.json` is the floor, for when Play cannot be read. Optional `ios`: the same three fields for the newest iPhone build TestFlight gives external testers (`tools/testflight_build.py`: App Store Connect API, read only, builds in state `IN_BETA_TESTING`, runtime from Expo; secrets `ASC_KEY_ID`, `ASC_ISSUER_ID`, `ASC_PRIVATE_KEY`); no hold, since Apple says when a build reached the testers; an iPhone on another runtime offers to open TestFlight. `apps[]` in `apps.json` order: `id`, `name`, `summary`, `repo`, `license`, `category`,
`icon`, `title`, `cover`, `guide`, `featured` (the last four for the landing page; the phone app shows `title` and a `.webp` `cover` on the application's page in Discover), `coverSha256` (the cover file's SHA-256, when `site/` holds it: the phone checks the picture against it),
`source` (community applications only, when `apps/<id>.json` at the newest listed release names it: the
repository its code comes from, `owner/name`; the phone app shows its owner as the developer and sends
the application's problems to its issues),
`releases[]` (newest first, at most 6: the stable releases and the pre-releases newer than the
newest stable one, which stays however many came after it: a phone without betas installs it): `version`, `sequence` (a string), `prerelease`, `date`, `page`, `compat`,
`bridge`, `properties`, `text`, `uses` (the package's capabilities, `bridge-uses` then
`bridge-optional`; null for NBT Manager), `notes`, `files[]` (`name`, `url`, `size`, `sha256`,
`version`, `sequence`, `format`: the file's magic, `NBTMGR1`, `NBTMGR2` (compressed), or
`NBTRLS1` to `NBTRLS4`, which the phone compares with the formats the car's `/v1/manager`
lists), one per release, its manifest's platform `qnx6.5-armv7le` (NBT EVO). `platforms`: the other
head units, `{"qnx6.5-x86": {"apps": [...]}}` (the NBT) and `linux3.12-armv7hf` (the EntryNav2), each
`apps[]` in the same shape, for the applications `apps.json` lists there, their files' manifests
naming that platform (the EntryNav2's applications: NBT EVO's);
`apps` never holds them, since older phones and installers read it for any car. `notes` is what the release's page
says before its rule, as plain lines (`### Heading`, `- item` or a sentence; at most 24 of 300
characters, empty for a page without notes): the phone app shows them as what is new.

`deltas[]`, on the newest release and the newest stable one only: the release's patches
(`.nbtd`, the manager's PROTOCOL.md "Patch updates"), which a phone downloads and sends instead
of the file when the car runs the version `from`; without `from`, the whole release compressed
(NBT Manager only), for any version. Each has `size` and `sha256`; its address is the file's
`url` with the extension replaced by `-from-<from>.nbtd` or `-whole.nbtd`. A phone that does not
know them takes the file. Phones refuse a catalog over 1 MiB: near it the builder drops the
oldest versions' patches and says so in the run.

## Licence

MPL-2.0 ([LICENSE](LICENSE)). NBTFoundry artwork is under MPL-2.0;
third-party artwork notices are in `site/notices/`.

The catalog also lists phone installer action cores in `installerCore`, separate
from applications. `tools/installer_cores.py` verifies `.nbtc` files from the
installer repository with `keys/installer-core-public.pem`, then retains the
newest stable and newer beta versions for each native interface version.

App-owned icons use `iconSource: "release/icon.png"` in `apps.json`. The catalog
builder fetches that path directly from the application's release tag, writes a
content-addressed PNG beside the catalog, and publishes `icon` and `iconSha256`
on each release and the application. Rendering copies these PNGs into `icons/`.
For community apps, keep `repo: "NBTFoundry/community-apps"`: the builder reads
`apps/<id>.json` at the `<id>-vX.Y.Z` release tag and fetches `iconSource` from
that entry's author repository and pinned commit. The entry's version must match
the release. Authors can follow the community
[app icon guide](https://github.com/NBTFoundry/community-apps/blob/main/docs/app-icons.md).
Include the relevant copyright and licence notices on the website when listing
third-party icons; see `site/notices/`. The website does not extract artwork from `.nbt` packages. Historical releases
without that repository path keep the fallback artwork. Phones use per-release
artwork to avoid showing another version's icon.
