#!/usr/bin/env bash
# SPDX-License-Identifier: MPL-2.0
# The hero's application clips, from the applications' own desktop builds:
#
#   tools/hero_clips.sh [gauges] [doom]          (both without an argument)
#
# gauges  site/screens/gauges-live.mp4 and engine-live.mp4, with their posters
#         gauges-drive.webp and engine-drive.webp: the Transmission and Engine pages
#         over nf-gauges' simulated drive, a seamless loop (`make host` there:
#         build/gauges-shot), in the BMW theme.
# doom    site/screens/doom-live.mp4: the attract loop's first demo, from nf-doom's
#         host build under Xvfb (`make doom-host` there), framed as the 1440x540 panel.
#
# 30 pictures a second, 960x360. The repositories are ../nf-gauges and ../nf-doom
# (NBT_GAUGES_DIR, NBT_DOOM_DIR). Needs ffmpeg (libx264, libwebp); Doom also Xvfb.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
screens="$root/site/screens"
gauges="${NBT_GAUGES_DIR:-$root/../nf-gauges}"
doom="${NBT_DOOM_DIR:-$root/../nf-doom}"
fps=30
work="$(mktemp -d)"
cleanup() {
  [[ -n "${game:-}" ]] && kill "$game" 2>/dev/null || true
  [[ -n "${xvfb:-}" ]] && kill "$xvfb" 2>/dev/null || true
  rm -rf "${work:?}"
}
trap cleanup EXIT

# clip <lossless recording> <target.mp4> [filter before the scale]
clip() {
  ffmpeg -loglevel error -y -i "$1" -an -vf "${3:+$3,}scale=960:360:flags=lanczos" \
    -c:v libx264 -preset veryslow -crf 23 -pix_fmt yuv420p -movflags +faststart "$2"
}

# page <gauges-shot page> <clip name> <poster name> <the poster's second>
page() {
  [[ -x "$gauges/build/gauges-shot" ]] || { echo "build $gauges/build/gauges-shot first (make host)" >&2; exit 1; }
  NBT_THEME=bmw NBT_LANGUAGE=en "$gauges/build/gauges-shot" --frames "$1" 1440 540 "$fps" |
    ffmpeg -loglevel error -y -f rawvideo -pixel_format bgr0 -video_size 1440x540 -framerate "$fps" -i - \
      -c:v libx264rgb -crf 0 -preset ultrafast "$work/$1.mkv"
  clip "$work/$1.mkv" "$screens/$2.mp4"
  ffmpeg -loglevel error -y -ss "$4" -i "$work/$1.mkv" -frames:v 1 -vf "scale=1280:480:flags=lanczos" \
    -c:v libwebp -quality 86 -compression_level 6 "$screens/$3.webp"
}

record_doom() {
  local bin="$doom/build/nbt-doom-host" seconds=9
  [[ -x "$bin" ]] || { echo "build $bin first (make doom-host)" >&2; exit 1; }
  exec 3<> >(:)
  Xvfb -displayfd 3 -screen 0 1280x480x24 -nolisten tcp 2>/dev/null &
  xvfb=$!
  read -r -t 10 number <&3 || { echo "Xvfb did not start" >&2; exit 1; }
  mkdir -p "$work/data"
  DISPLAY=":$number" LIBGL_ALWAYS_SOFTWARE=1 NBT_NO_AUDIO=1 NBT_DATA_DIR="$work/data" \
    "$bin" -nosound >"$work/doom.log" 2>&1 &
  game=$!
  # The title screen comes first; record once the demo's level is loaded.
  for _ in $(seq 100); do
    grep -q '^gld_Precache' "$work/doom.log" && break
    kill -0 "$game" 2>/dev/null || { cat "$work/doom.log" >&2; exit 1; }
    sleep 0.2
  done
  grep -q '^gld_Precache' "$work/doom.log" || { echo "the demo did not start" >&2; exit 1; }
  sleep 1
  ffmpeg -loglevel error -y -f x11grab -draw_mouse 0 -framerate "$fps" -video_size 1280x480 \
    -i ":$number" -t "$seconds" -c:v libx264rgb -crf 0 -preset ultrafast "$work/doom.mkv"
  clip "$work/doom.mkv" "$screens/doom-live.mp4" "pad=1440:540:(ow-iw)/2:(oh-ih)/2:black"
}

[[ $# -gt 0 ]] || set -- gauges doom
for what in "$@"; do
  case "$what" in
    gauges) page transmission gauges-live gauges-drive 6; page engine engine-live engine-drive 5 ;;
    doom) record_doom ;;
    *) echo "usage: $0 [gauges] [doom]" >&2; exit 1 ;;
  esac
done
echo "clips in $screens"
