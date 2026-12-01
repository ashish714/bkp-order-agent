"""Light overlays (light leaks, film burn, lens flare, particles, bokeh, smoke) and blur masks.

Each overlay is a short seamless loop drawn with numpy at half size on black. The renderer
loops it over the video, scales it up and screen-blends it on top (bright parts add light,
black does nothing), so it costs one cheap extra input instead of per-frame Python work.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .transitions import write_frames

LOOP = 4.0          # seconds; overlays repeat every LOOP seconds
FPS = 30
OVERLAYS = ("light_leak", "film_burn", "lens_flare", "particles", "bokeh", "smoke")
OPACITY = {"light_leak": 0.75, "film_burn": 0.9, "lens_flare": 0.85, "particles": 0.9, "bokeh": 0.55,
           "smoke": 0.45}


def _grid(w, h):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return x / w, y / h


def _blob(x, y, cx, cy, r):
    return np.exp(-(((x - cx) ** 2) + ((y - cy) ** 2)) / (2 * r * r))


def _periodic_noise(w, h, scale, rng):
    """Smooth noise that tiles in both directions (random phases on a periodic grid)."""
    fx = np.fft.fftfreq(w)[None, :]
    fy = np.fft.fftfreq(h)[:, None]
    f = np.sqrt(fx ** 2 + fy ** 2)
    amp = np.exp(-(f * scale) ** 2 * 40)
    amp[0, 0] = 0
    spec = amp * np.exp(2j * np.pi * rng.random((h, w)))
    n = np.real(np.fft.ifft2(spec))
    n = (n - n.min()) / (n.max() - n.min() + 1e-6)
    return n.astype(np.float32)


def _frames(kind: str, w: int, h: int, n: int, seed: int = 3) -> list[Image.Image]:
    rng = np.random.default_rng(seed)
    x, y = _grid(w, h)
    aspect = h / w
    out = []
    if kind == "particles":
        k = 140
        px, py = rng.random(k), rng.random(k)
        speed = rng.choice([0, 1], k, p=[0.4, 0.6])   # whole screens per loop, so the loop is seamless
        size = rng.uniform(1.0, 3.2, k)
        tw = rng.random(k) * 2 * np.pi
    if kind == "bokeh":
        k = 22
        bx, by = rng.random(k), rng.random(k)
        br = rng.uniform(0.04, 0.11, k)
        bc = rng.choice(np.array([[1, .85, .6], [1, .7, .5], [.7, .8, 1], [1, 1, .9]]), k)
        ph = rng.random(k) * 2 * np.pi
    if kind == "smoke":
        noise = _periodic_noise(w, h, 9, rng)
        noise2 = _periodic_noise(w, h, 5, rng)
    for i in range(n):
        t = i / n                                     # 0..1 around the loop
        a = 2 * math.pi * t
        img = np.zeros((h, w, 3), np.float32)
        if kind == "light_leak":
            for (cx0, cy0, r, col, sp) in ((0.05, 0.25, 0.45, (1.0, 0.45, 0.1), 1),
                                            (0.95, 0.75, 0.4, (1.0, 0.2, 0.3), 2),
                                            (0.6, 0.0, 0.35, (1.0, 0.8, 0.3), 1)):
                cx = cx0 + 0.18 * math.sin(a * sp + cx0 * 7)
                cy = cy0 + 0.12 * math.cos(a * sp + cy0 * 5)
                inten = 0.55 + 0.45 * math.sin(a * sp + r * 11)
                m = _blob(x, y * aspect, cx, cy * aspect, r) * inten
                img += m[..., None] * np.array(col, np.float32)
        elif kind == "film_burn":
            burst = max(0.0, math.sin(a)) ** 3 + 0.8 * max(0.0, math.sin(2 * a + 2.0)) ** 6
            edge = np.minimum(np.minimum(x, 1 - x), np.minimum(y, 1 - y) / aspect)
            flick = 0.85 + 0.15 * math.sin(a * 23)
            m = np.exp(-edge / (0.05 + 0.25 * burst)) * (0.3 + burst) * flick
            m += _blob(x, y * aspect, 0.15 + 0.7 * t, 0.3 * aspect, 0.3) * burst
            img = np.stack([m * 1.0, m * 0.55, m * 0.18], -1)
            img = img + np.clip(m - 0.8, 0, None)[..., None] * 1.5      # white-hot core
        elif kind == "lens_flare":
            sx = 0.78 + 0.08 * math.sin(a)
            sy = 0.18 + 0.04 * math.cos(a)
            sun = _blob(x, y * aspect, sx, sy * aspect, 0.035) * 1.6 + _blob(x, y * aspect, sx, sy * aspect, 0.16) * 0.5
            streak = np.exp(-((y - sy) * aspect / 0.006) ** 2) * np.exp(-np.abs(x - sx) / 0.35) * 0.9
            img += (sun + streak)[..., None] * np.array([1, 0.92, 0.75], np.float32)
            for k_, (f, r, col) in enumerate(((0.35, 0.05, (0.4, 0.8, 1)), (0.7, 0.03, (1, 0.6, 0.3)),
                                               (1.25, 0.08, (0.5, 1, 0.6)), (1.6, 0.04, (0.8, 0.5, 1)))):
                gx, gy = sx + (0.5 - sx) * 2 * f, sy + (0.5 - sy) * 2 * f   # ghosts along the line through centre
                d = np.sqrt((x - gx) ** 2 + ((y - gy) * aspect) ** 2)
                ring = np.clip(1 - np.abs(d - r) / (r * 0.6), 0, 1) * 0.25 + (d < r) * 0.12
                img += ring[..., None] * np.array(col, np.float32)
        elif kind == "particles":
            pass
        elif kind == "bokeh":
            for j in range(len(bx)):
                cx = (bx[j] + 0.05 * math.sin(a + ph[j])) % 1
                cy = by[j] + 0.03 * math.cos(a + ph[j])
                d = np.sqrt((x - cx) ** 2 + ((y - cy) * aspect) ** 2)
                disc = np.clip((br[j] - d) / (br[j] * 0.15), 0, 1) * (0.35 + 0.25 * math.sin(a + ph[j]))
                img += disc[..., None] * bc[j]
        elif kind == "smoke":
            sh = int(round(t * w))
            n1 = np.roll(noise, sh, axis=1)
            n2 = np.roll(noise2, -int(round(t * h)), axis=0)
            m = np.clip((n1 * 0.6 + n2 * 0.6) - 0.55, 0, None) * 1.8
            m *= (0.4 + 0.6 * y)                                  # thicker near the bottom
            img = np.repeat(m[..., None], 3, -1) * np.array([0.9, 0.9, 0.95], np.float32)
        im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
        if kind == "particles":
            d = ImageDraw.Draw(im)
            for j in range(len(px)):
                cx = (px[j] + 0.02 * math.sin(a * 2 + tw[j])) % 1 * w
                cy = (py[j] - speed[j] * t) % 1 * h
                b = int(170 + 85 * math.sin(a * 3 + tw[j]))
                r = size[j]
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(b, int(b * 0.9), int(b * 0.7)))
            im = im.filter(ImageFilter.GaussianBlur(0.8))
        out.append(im)
    return out


def make_overlay(kind: str, size: tuple[int, int], out: Path) -> Path:
    """A LOOP-second seamless overlay at half the video size."""
    W, H = size
    w, h = (W // 2) // 2 * 2, (H // 2) // 2 * 2
    write_frames(_frames(kind, w, h, int(LOOP * FPS)), out)
    return out


def blur_mask(kind: str, size: tuple[int, int], out: Path) -> Path:
    """Greyscale mask: white where the blurred copy shows. tilt_shift = top and bottom bands;
    cinematic_blur = soft edges around a sharp centre."""
    W, H = size
    x, y = _grid(W // 4, H // 4)
    if kind == "tilt_shift":
        m = np.clip((np.abs(y - 0.52) - 0.12) / 0.2, 0, 1)
    else:
        m = np.clip((np.sqrt(((x - 0.5) * 1.0) ** 2 + ((y - 0.5) * 1.0) ** 2) - 0.25) / 0.3, 0, 1)
    im = Image.fromarray((m * 255).astype(np.uint8), "L").resize((W, H), Image.BILINEAR)
    im.save(out)
    return out
