"""Videos for the example parts, as animated GIFs (they play inline on GitHub; no ffmpeg needed).

* timelapse(): Mastercam's own graphics window after each step of the test, with a caption.
* RemovalRecorder: the independent Z-map cutting the stock tool by tool, shaded as a height map.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _font(size: int):
    for name in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _caption(img: Image.Image, text: str, sub: str = "") -> Image.Image:
    img = img.convert("RGB")
    bar = 54 if sub else 34
    out = Image.new("RGB", (img.width, img.height + bar), (24, 28, 36))
    out.paste(img, (0, bar))
    d = ImageDraw.Draw(out)
    d.text((10, 6), text[:110], fill=(235, 238, 245), font=_font(18))
    if sub:
        d.text((10, 30), sub[:130], fill=(160, 170, 190), font=_font(14))
    return out


def timelapse(frames: list[tuple[Path, str]], out: Path, title: str, width: int = 960, ms: int = 900) -> Path | None:
    imgs = []
    for i, (path, label) in enumerate(frames):
        try:
            im = Image.open(path)
        except OSError:
            continue
        im.thumbnail((width, width))
        imgs.append(_caption(im, f"{title}  ({i + 1}/{len(frames)})", label))
    if not imgs:
        return None
    size = imgs[0].size
    imgs = [im if im.size == size else im.resize(size) for im in imgs]
    durations = [ms] * len(imgs)
    durations[-1] = ms * 4
    pal = [im.quantize(colors=255, method=Image.Quantize.MEDIANCUT) for im in imgs]
    pal[0].save(out, save_all=True, append_images=pal[1:], duration=durations, loop=0, optimize=True)
    return out


def shade(z: np.ndarray, zmin: float, zmax: float, res: float) -> Image.Image:
    """Height map -> RGB: color by depth (blue deep .. warm high) with hill shading so walls read as 3D."""
    t = np.clip((z - zmin) / max(zmax - zmin, 1e-9), 0, 1)
    gy, gx = np.gradient(z, res)
    light = np.array([-0.5, 0.6, 0.62])
    light /= np.linalg.norm(light)
    n = np.dstack([-gx, -gy, np.ones_like(z)])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    lum = np.clip(0.35 + 0.65 * (n @ light), 0, 1)
    lo = np.array([40, 70, 150], float)
    mid = np.array([90, 170, 160], float)
    hi = np.array([235, 215, 160], float)
    rgb = np.where(t[..., None] < 0.5, lo + (mid - lo) * (t[..., None] * 2), mid + (hi - mid) * ((t[..., None] - 0.5) * 2))
    rgb = rgb * lum[..., None]
    return Image.fromarray(np.flipud(rgb.clip(0, 255).astype(np.uint8)))  # +Y up


class RemovalRecorder:
    """Pass as ZMap.run(..., recorder=r): grabs a frame every `every` stamps and at each tool change."""

    def __init__(self, zmin: float, zmax: float, res: float, every: int = 1500, max_frames: int = 160):
        self.zmin, self.zmax, self.res = zmin, zmax, res
        self.every = every
        self.max_frames = max_frames
        self.frames: list[tuple[np.ndarray, str]] = []
        self.count = 0

    def stamp(self, zmap, label: str) -> None:
        self.count += 1
        if self.count % self.every == 0:
            self.grab(zmap, label)

    def grab(self, zmap, label: str) -> None:
        self.frames.append((zmap.z.copy(), label))

    def save(self, out: Path, title: str, width: int = 900) -> Path | None:
        frames = self.frames
        if not frames:
            return None
        if len(frames) > self.max_frames:
            idx = np.linspace(0, len(frames) - 1, self.max_frames).round().astype(int)
            frames = [frames[i] for i in idx]
        imgs = []
        for z, label in frames:
            im = shade(z, self.zmin, self.zmax, self.res)
            scale = width / im.width
            im = im.resize((width, max(1, int(im.height * scale))), Image.Resampling.LANCZOS)
            imgs.append(_caption(im, title + ": material removal from the posted NC", label))
        durations = [80] * len(imgs)
        durations[-1] = 3000
        pal = [im.quantize(colors=255, method=Image.Quantize.MEDIANCUT) for im in imgs]
        pal[0].save(out, save_all=True, append_images=pal[1:], duration=durations, loop=0, optimize=True)
        # and the finished state as a still
        last = shade(frames[-1][0], self.zmin, self.zmax, self.res)
        last = last.resize((width, max(1, int(last.height * width / last.width))), Image.Resampling.LANCZOS)
        _caption(last, title, "Z-map of the finished program (independent of Mastercam)").save(out.with_suffix(".png"))
        return out
