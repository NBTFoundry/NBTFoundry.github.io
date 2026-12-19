#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""The landing page's phone-beside-car images, composed from the two repositories' captures.

    python3 -I tools/phone_car.py themes <phone folder> <car folder>
    python3 -I tools/phone_car.py install <phone folder>/install.webp <car folder>/install.mp4

themes   site/assets/theme-{bmw,mini,supra}.webp from <phone folder>/theme-<name>.png (the phone
         app's `scripts/capture_screens.py --themes`) and <car folder>/<name>-apps.png (the
         manager's `tools/capture_ui.py --site`: its menu, the catalog's apps, in that theme).
         A theme without a phone capture keeps the slide's phone: only its car screen changes.
install  site/assets/phone-install.mp4 and its still (the video's poster) from the phone app's
         install clip (`scripts/capture_screens.py --themes`: 30 pictures a second, dark) and
         the manager's (`tools/capture_ui.py --site`), each warped in time so that both show
         the same moment. If <phone folder>/install.webp does not exist, keeps the existing phone
         half from site/assets/phone-install.mp4. After a new recording, set PHONE and
         CAR again: --sheet <png> lays a clip out over time.

Needs Pillow and ffmpeg.
"""
import argparse
import bisect
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageSequence

ASSETS = Path(__file__).resolve().parents[1] / 'site' / 'assets'
BACKGROUND = (10, 13, 18)
# (second of the result, second of the recording). The result: the tap at 1.6, the package
# arriving on the car until its review at 3.9, the driver's confirmation at 6.3, the result at
# 10.4, then the phone's page and its Apps tab. The desk car takes a package at once, so the
# phone's recording waits on "Confirm on the car" from its tap to the result: that wait plays
# twice (a step back at 6.3), and the recording's own waits are cut (12.3, 13.1).
PHONE = [(0, 2.15), (1.6, 3.75), (2.0, 4.15), (6.3, 8.45), (6.301, 5.35), (10.2, 9.25), (11.4, 10.45),
         (12.3, 11.35), (12.301, 14.9), (13.1, 15.7), (13.101, 21.2), (14.9, 23.0)]
CAR = [(0, 0.0), (1.6, 1.5), (3.9, 3.5), (6.3, 6.23), (10.4, 10.33), (14.9, 14.0)]
STILL_AT = 11.6
FPS = 30


def themes(phone, car):
    width, height, phone_h, car_size = 1800, 675, 615, (1260, 472)
    for theme in ('bmw', 'mini', 'supra'):
        screen = Image.open(car / f'{theme}-apps.png').convert('RGB').resize(car_size, Image.LANCZOS)
        if (phone / f'theme-{theme}.png').exists():
            shot = Image.open(phone / f'theme-{theme}.png').convert('RGBA')
            shot = shot.resize((shot.width * phone_h // shot.height, phone_h), Image.LANCZOS)
            slide = Image.new('RGB', (width, height), BACKGROUND)
            slide.paste(shot, (111, (height - phone_h) // 2), shot)
        else:
            slide = Image.open(ASSETS / f'theme-{theme}.webp').convert('RGB')
        slide.paste(screen, (474, (height - car_size[1]) // 2))
        slide.save(ASSETS / f'theme-{theme}.webp', quality=86, method=6)


def load(path, size=None):
    if path.suffix == '.mp4':
        return video(path, size)
    times, frames, second = [], [], 0.0
    for frame in ImageSequence.Iterator(Image.open(path)):
        picture = frame.convert('RGBA')
        times.append(second)
        frames.append(picture.resize(size, Image.LANCZOS) if size else picture)
        second += frame.info.get('duration', 83) / 1000.0
    return times, frames, second


def video(path, size):
    """The frames of a video, as `load` gives an animated picture's."""
    if not size:
        size = tuple(int(n) for n in subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of',
             'csv=p=0', str(path)], check=True, capture_output=True, text=True).stdout.strip().split(','))
    raw = subprocess.run(['ffmpeg', '-loglevel', 'error', '-i', str(path), '-vf',
                          f'fps={FPS},scale={size[0]}:{size[1]}:flags=lanczos', '-f', 'rawvideo',
                          '-pix_fmt', 'rgba', '-'], check=True, capture_output=True).stdout
    length = size[0] * size[1] * 4
    frames = [Image.frombytes('RGBA', size, raw[n:n + length]) for n in range(0, len(raw), length)]
    return [n / FPS for n in range(len(frames))], frames, len(frames) / FPS


def at(clip, second):
    return clip[1][max(0, bisect.bisect_right(clip[0], second) - 1)]


def warp(points, second):
    for (out0, in0), (out1, in1) in zip(points, points[1:]):
        if out0 <= second <= out1:
            return in0 + (in1 - in0) * (second - out0) / (out1 - out0)
    return points[-1][1]


def install(phone_path, car_path):
    keep_phone = not phone_path.exists()
    base = load(ASSETS / 'phone-install.mp4', (1200, 450)) if keep_phone else None
    phone = None if keep_phone else load(phone_path, (190, 410))
    car = load(car_path, (840, 315))
    frames = []
    for n in range(int(PHONE[-1][0] * FPS) + 1):
        if keep_phone:
            frame = at(base, n / FPS).convert('RGB')
        else:
            frame = Image.new('RGB', (1200, 450), BACKGROUND)
            shot = at(phone, warp(PHONE, n / FPS))
            frame.paste(shot, (74, 20), shot)
        frame.paste(at(car, warp(CAR, n / FPS)).convert('RGB'), (316, 67))
        frames.append(frame)
    subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-video_size',
                    '1200x450', '-framerate', str(FPS), '-i', '-', '-an', '-c:v', 'libx264', '-preset', 'veryslow',
                    '-crf', '23', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
                    str(ASSETS / 'phone-install.mp4')], input=b''.join(f.tobytes() for f in frames), check=True)
    frames[int(STILL_AT * FPS)].save(ASSETS / 'phone-install-still.webp', quality=84, method=6)


def sheet(path, target, step=0.5, columns=10, height=240):
    """One picture of `path` every `step` seconds, each under its second."""
    clip = load(path)
    width = clip[1][0].width * height // clip[1][0].height
    count = int(clip[2] / step) + 1
    page = Image.new('RGB', (columns * (width + 4), -(-count // columns) * (height + 16)), (50, 50, 50))
    draw = ImageDraw.Draw(page)
    for n in range(count):
        x, y = (n % columns) * (width + 4), (n // columns) * (height + 16)
        picture = at(clip, n * step).resize((width, height))
        page.paste(picture, (x, y + 14), picture)
        draw.text((x + 2, y + 1), f'{n * step:.1f}', fill=(255, 255, 0))
    page.save(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('what', choices=('themes', 'install'))
    parser.add_argument('phone', type=Path)
    parser.add_argument('car', type=Path)
    parser.add_argument('--sheet', type=Path, help='install: only lay the phone clip out over time, here')
    args = parser.parse_args()
    if args.what == 'themes':
        themes(args.phone, args.car)
    elif args.sheet:
        sheet(args.phone, args.sheet)
    else:
        install(args.phone, args.car)


if __name__ == '__main__':
    main()
