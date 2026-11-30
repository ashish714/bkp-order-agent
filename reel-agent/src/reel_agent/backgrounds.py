"""Style backgrounds: put the people / product from the raw footage in front of a themed scene.

"GTA 6 style" -> a sunset city with palm trees behind the subject, a warm magenta/orange
grade, outlined text and whip transitions. How it works:

1. backdrop(): draws the style's scene with Pillow (sunset city, neon city, synthwave,
   anime sky, comic burst, horror night, dreamy bokeh, outer space). It's drawn a bit
   larger than the frame and drifts slowly, so it feels alive.
2. Segmenter: finds the subject in each frame with the small U2-Net model (u2netp, 4.5 MB,
   run with onnxruntime, downloaded once to ~/.reel-agent/models).
3. apply_background(): re-encodes a rendered shot with the subject over the scene
   ("replace"), or the whole shot in a rounded card over the scene ("frame"). Shots where no
   clear subject is found, or when onnxruntime isn't installed, use the card.
"""
from __future__ import annotations

import math
import os
import random
import subprocess
import threading
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import encode, procs

FPS = 30
MODEL_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx"
DRIFT = 1.12   # backdrop is drawn this much larger than the frame, and pans across it


def _log(msg: str) -> None:
    print(f"[reel] {msg}", flush=True)


# ---------------------------------------------------------------- drawing helpers
def _gradient(size, stops) -> Image.Image:
    """Vertical gradient. stops = [(0.0, (r,g,b)), ..., (1.0, (r,g,b))]."""
    W, H = size
    ys = np.linspace(0, 1, H)
    pos = [p for p, _ in stops]
    cols = np.array([c for _, c in stops], dtype=np.float32)
    col = np.stack([np.interp(ys, pos, cols[:, k]) for k in range(3)], axis=1)
    arr = np.repeat(col[:, None, :], W, axis=1).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def _glow(img: Image.Image, layer: Image.Image, radius: float, strength: float = 1.0) -> Image.Image:
    """Add a blurred copy of an RGBA layer (screen-ish), then the sharp layer on top."""
    blurred = layer.filter(ImageFilter.GaussianBlur(radius))
    if strength != 1.0:
        a = blurred.getchannel("A").point(lambda v: min(255, int(v * strength)))
        blurred.putalpha(a)
    img = img.convert("RGBA")
    img.alpha_composite(blurred)
    img.alpha_composite(layer)
    return img.convert("RGB")


def _striped_sun(size, cx, cy, r, top, bottom, gap_from=0.5) -> Image.Image:
    W, H = size
    sun = _gradient((2 * r, 2 * r), [(0, top), (1, bottom)]).convert("RGBA")
    mask = Image.new("L", (2 * r, 2 * r), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse([0, 0, 2 * r - 1, 2 * r - 1], fill=255)
    y, k = int(2 * r * gap_from), 0
    while y < 2 * r:
        h = 3 + k * 2
        d.rectangle([0, y, 2 * r, y + h], fill=0)
        y += h + max(10, 26 - k * 3)
        k += 1
    sun.putalpha(mask)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.paste(sun, (int(cx - r), int(cy - r)), sun)
    return layer


def _skyline(d: ImageDraw.ImageDraw, W: int, base: int, rng: random.Random, color, max_h: int,
             windows=None, min_w=40, max_w=120) -> None:
    x = -20
    while x < W:
        w = rng.randint(min_w, max_w)
        h = rng.randint(max_h // 4, max_h)
        d.rectangle([x, base - h, x + w, base], fill=color)
        if rng.random() < 0.25:  # antenna / spire
            d.rectangle([x + w // 2 - 2, base - h - rng.randint(20, 70), x + w // 2 + 2, base - h], fill=color)
        if windows:
            for wy in range(base - h + 12, base - 10, 22):
                for wx in range(x + 8, x + w - 10, 18):
                    if rng.random() < 0.35:
                        d.rectangle([wx, wy, wx + 7, wy + 10], fill=rng.choice(windows))
        x += w + rng.randint(-10, 8)


def _palm(d: ImageDraw.ImageDraw, x: float, base: float, height: float, lean: float, color, width: int) -> None:
    """Palm silhouette: curved tapering trunk and drooping, leaf-shaped fronds."""
    pts = [(x + lean * height * (i / 20) ** 2, base - height * i / 20) for i in range(21)]
    for i in range(20):
        w = width * (1.25 - 0.55 * i / 20)
        d.line([pts[i], pts[i + 1]], fill=color, width=max(2, int(w)))
    tx, ty = pts[-1]
    L0 = height * 0.36
    for k in range(10):
        ang = math.radians(-180 + k * 20 + (8 if k % 2 else -4))
        L = L0 * (0.75 + 0.25 * math.sin(k * 1.7) ** 2)
        droop = 0.55 + 0.35 * abs(math.cos(ang))
        spine = [(tx + math.cos(ang) * L * t, ty + math.sin(ang) * L * t + droop * L * t * t) for t in
                 [i / 14 for i in range(15)]]
        left, right = [], []
        for i, (px, py) in enumerate(spine):
            t = i / 14
            nx, ny = spine[min(i + 1, 14)][0] - spine[max(i - 1, 0)][0], spine[min(i + 1, 14)][1] - spine[max(i - 1, 0)][1]
            nl = math.hypot(nx, ny) or 1
            hw = width * 1.6 * math.sin(math.pi * min(t * 1.15, 1)) + 1
            left.append((px - ny / nl * hw, py + nx / nl * hw))
            right.append((px + ny / nl * hw, py - nx / nl * hw))
        d.polygon(left + right[::-1], fill=color)
    d.ellipse([tx - width * 1.3, ty - width * 1.1, tx + width * 1.3, ty + width * 1.1], fill=color)


def _clouds(img: Image.Image, rng: random.Random, n: int, y_range, color=(255, 255, 255, 230)) -> Image.Image:
    W, H = img.size
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(n):
        cx, cy = rng.uniform(-0.1, 1.1) * W, rng.uniform(*y_range) * H
        s = rng.uniform(0.08, 0.18) * W
        for _ in range(7):
            ox, oy = rng.uniform(-1.2, 1.2) * s, rng.uniform(-0.3, 0.3) * s
            r = rng.uniform(0.4, 0.8) * s
            d.ellipse([cx + ox - r, cy + oy - r * 0.7, cx + ox + r, cy + oy + r * 0.7], fill=color)
    layer = layer.filter(ImageFilter.GaussianBlur(W / 200))
    img = img.convert("RGBA")
    img.alpha_composite(layer)
    return img.convert("RGB")


def _perspective_grid(size, horizon: int, color, lines=18, rows=12, width=3) -> Image.Image:
    W, H = size
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i in range(-lines, lines + 1):
        d.line([(W / 2 + i * W / lines * 0.12, horizon), (W / 2 + i * W / lines * 2.2, H)], fill=color, width=width)
    for k in range(1, rows + 1):
        y = horizon + (H - horizon) * (k / rows) ** 2.2
        d.line([(0, y), (W, y)], fill=color, width=width)
    return layer


# ---------------------------------------------------------------- scenes
def _sunset_city(size, rng):
    W, H = size
    hz = int(H * 0.60)
    img = _gradient(size, [(0, (38, 14, 82)), (0.30, (122, 32, 140)), (0.48, (232, 72, 140)),
                           (0.60, (255, 150, 80)), (0.61, (60, 18, 70)), (1, (16, 6, 34))])
    img = _glow(img, _striped_sun(size, W * 0.5, hz - W * 0.05, int(W * 0.30), (255, 230, 120), (255, 70, 120)),
                W / 25, 0.9)
    d = ImageDraw.Draw(img)
    _skyline(d, W, hz, rng, (44, 12, 60), int(H * 0.16), min_w=int(W * 0.04), max_w=int(W * 0.11))
    for k in range(14):  # sun reflection on the water
        y = hz + 10 + k * (H - hz) / 16
        w = W * (0.35 - k * 0.018)
        if w > 0:
            d.rectangle([W / 2 - w / 2, y, W / 2 + w / 2, y + 3 + k * 0.6], fill=(255, 120, 110))
    pc = (20, 6, 28)
    _palm(d, W * 0.02, H * 1.02, H * 0.58, 0.16, pc, int(W * 0.02))
    _palm(d, W * 0.99, H * 1.02, H * 0.50, -0.20, pc, int(W * 0.018))
    _palm(d, W * 0.90, H * 1.02, H * 0.36, -0.06, pc, int(W * 0.014))
    return img


def _cyberpunk(size, rng):
    W, H = size
    hz = int(H * 0.68)
    img = _gradient(size, [(0, (6, 2, 20)), (0.55, (40, 8, 70)), (0.68, (90, 20, 110)), (0.681, (8, 4, 18)),
                           (1, (4, 2, 10))])
    d = ImageDraw.Draw(img)
    rng2 = random.Random(rng.random())
    _skyline(d, W, hz, rng2, (14, 8, 30), int(H * 0.45), windows=[(0, 240, 255), (255, 40, 200), (255, 220, 90)],
             min_w=int(W * 0.06), max_w=int(W * 0.16))
    _skyline(d, W, hz, rng, (6, 4, 16), int(H * 0.25), windows=[(0, 200, 255), (255, 60, 180)],
             min_w=int(W * 0.05), max_w=int(W * 0.12))
    signs = Image.new("RGBA", size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(signs)
    for _ in range(7):
        x, y = rng.uniform(0.05, 0.9) * W, rng.uniform(0.25, 0.6) * H
        c = rng.choice([(0, 240, 255, 255), (255, 40, 200, 255), (180, 80, 255, 255)])
        sd.rectangle([x, y, x + rng.uniform(0.04, 0.12) * W, y + rng.uniform(0.01, 0.03) * H], outline=c, width=5)
    img = _glow(img, signs, W / 60, 1.6)
    return _glow(img, _perspective_grid(size, hz, (255, 40, 200, 220), width=4), W / 90, 1.5)


def _synthwave(size, rng):
    W, H = size
    hz = int(H * 0.62)
    img = _gradient(size, [(0, (14, 4, 40)), (0.45, (90, 20, 120)), (0.62, (255, 90, 150)),
                           (0.621, (20, 4, 40)), (1, (10, 2, 24))])
    img = _glow(img, _striped_sun(size, W / 2, hz - W * 0.18, int(W * 0.34), (255, 225, 90), (255, 40, 160), 0.45),
                W / 20)
    d = ImageDraw.Draw(img)
    pts = [(0, hz)]
    x = 0
    while x < W:
        x += rng.uniform(0.06, 0.14) * W
        pts.append((x, hz - rng.uniform(0.02, 0.12) * H))
    pts += [(W, hz)]
    d.polygon(pts, fill=(40, 6, 70))
    return _glow(img, _perspective_grid(size, hz, (0, 230, 255, 255), width=4), W / 80, 1.4)


def _anime(size, rng):
    W, H = size
    img = _gradient(size, [(0, (60, 140, 235)), (0.55, (150, 210, 255)), (0.75, (225, 245, 255)), (1, (225, 245, 255))])
    img = _clouds(img, rng, 9, (0.12, 0.6))
    d = ImageDraw.Draw(img)
    d.ellipse([-W * 0.4, H * 0.72, W * 0.9, H * 1.4], fill=(110, 190, 90))
    d.ellipse([W * 0.2, H * 0.78, W * 1.5, H * 1.5], fill=(80, 165, 70))
    for _ in range(140):  # grass tufts
        x, y = rng.uniform(0, W), rng.uniform(0.8, 1.0) * H
        d.line([(x, y), (x + rng.uniform(-6, 6), y - rng.uniform(10, 26))], fill=(60, 140, 55), width=3)
    return img


def _comic(size, rng):
    W, H = size
    img = Image.new("RGB", size, (255, 214, 40))
    d = ImageDraw.Draw(img)
    cx, cy, R = W / 2, H * 0.45, max(W, H) * 1.5
    n = 28
    for k in range(n):
        if k % 2:
            continue
        a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
        d.polygon([(cx, cy), (cx + R * math.cos(a0), cy + R * math.sin(a0)),
                   (cx + R * math.cos(a1), cy + R * math.sin(a1))], fill=(240, 60, 40))
    dots = Image.new("L", size, 0)
    dd = ImageDraw.Draw(dots)
    step = max(W // 40, 14)
    for y in range(0, H, step):
        for x in range((y // step % 2) * step // 2, W, step):
            r = step * 0.18 * (0.5 + math.hypot(x - cx, y - cy) / max(W, H))
            dd.ellipse([x - r, y - r, x + r, y + r], fill=90)
    img.paste((40, 20, 20), (0, 0), dots)
    return img


def _horror(size, rng):
    W, H = size
    img = _gradient(size, [(0, (8, 4, 10)), (0.5, (40, 10, 18)), (0.8, (70, 16, 20)), (1, (10, 4, 6))])
    moon = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(moon).ellipse([W * 0.55, H * 0.1, W * 0.85, H * 0.1 + W * 0.3], fill=(240, 225, 200, 255))
    img = _glow(img, moon, W / 15, 1.3)
    d = ImageDraw.Draw(img)

    def branch(x, y, ang, L, w, depth):
        if depth == 0 or L < 8:
            return
        x2, y2 = x + L * math.cos(ang), y + L * math.sin(ang)
        d.line([(x, y), (x2, y2)], fill=(6, 2, 4), width=max(1, int(w)))
        for da in (-0.5, 0.35):
            branch(x2, y2, ang + da + rng.uniform(-0.2, 0.2), L * rng.uniform(0.6, 0.78), w * 0.65, depth - 1)

    branch(W * 0.12, H, -math.pi / 2 + 0.1, H * 0.22, W * 0.04, 8)
    branch(W * 0.9, H, -math.pi / 2 - 0.15, H * 0.17, W * 0.03, 7)
    fog = Image.fromarray((np.random.default_rng(rng.randint(0, 999)).random((H // 16, W // 16)) * 255).astype(np.uint8))
    fog = fog.resize(size, Image.BICUBIC).filter(ImageFilter.GaussianBlur(W / 30))
    fog = fog.point(lambda v: int(v * 0.45))
    img.paste((150, 130, 140), (0, 0), fog)
    return img


def _dreamy(size, rng):
    W, H = size
    img = _gradient(size, [(0, (255, 190, 220)), (0.5, (210, 190, 255)), (1, (170, 215, 255))])
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(40):
        x, y, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(0.02, 0.09) * W
        c = rng.choice([(255, 255, 255), (255, 230, 245), (230, 220, 255)])
        d.ellipse([x - r, y - r, x + r, y + r], fill=c + (rng.randint(40, 110),))
    layer = layer.filter(ImageFilter.GaussianBlur(W / 180))
    img = img.convert("RGBA")
    img.alpha_composite(layer)
    return img.convert("RGB")


def _space(size, rng):
    W, H = size
    img = Image.new("RGB", size, (2, 2, 10))
    neb = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(neb)
    for _ in range(9):
        x, y, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(0.2, 0.45) * W
        c = rng.choice([(120, 40, 200), (40, 90, 220), (220, 50, 140), (30, 160, 200)])
        d.ellipse([x - r, y - r, x + r, y + r], fill=c + (70,))
    img = img.convert("RGBA")
    img.alpha_composite(neb.filter(ImageFilter.GaussianBlur(W / 10)))
    d = ImageDraw.Draw(img)
    for _ in range(int(W * H / 2500)):
        x, y = rng.uniform(0, W), rng.uniform(0, H)
        r = rng.choice([1, 1, 1, 2, 2, 3])
        b = rng.randint(150, 255)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(b, b, 255, 255))
    pr = W * 0.22
    planet = _gradient((int(2 * pr), int(2 * pr)), [(0, (250, 170, 90)), (1, (120, 40, 60))]).convert("RGBA")
    m = Image.new("L", planet.size, 0)
    ImageDraw.Draw(m).ellipse([0, 0, planet.width - 1, planet.height - 1], fill=255)
    planet.putalpha(m)
    img.alpha_composite(planet, (int(W * 0.68 - pr), int(H * 0.16 - pr)))
    return img.convert("RGB")


SCENES = {"sunset_city": _sunset_city, "cyberpunk": _cyberpunk, "synthwave": _synthwave, "anime": _anime,
          "comic": _comic, "horror": _horror, "dreamy": _dreamy, "space": _space}


def backdrop(style: str, size: tuple[int, int], seed: int = 7) -> Image.Image:
    """The style's scene, DRIFT times larger than `size` so it can pan."""
    W, H = size
    big = (int(W * DRIFT) // 2 * 2, int(H * DRIFT) // 2 * 2)
    fn = SCENES.get(style, _dreamy)
    return fn(big, random.Random(seed))


# ---------------------------------------------------------------- subject segmentation
class Segmenter:
    """Subject mask with U2-Net (u2netp). Returns None from .get() when it can't run."""
    _lock = threading.Lock()
    _instance: "Segmenter | None" = None
    _failed = False

    def __init__(self, session):
        self.session = session
        self.input = session.get_inputs()[0].name

    @classmethod
    def get(cls) -> "Segmenter | None":
        with cls._lock:
            if cls._instance or cls._failed:
                return cls._instance
            try:
                import onnxruntime as ort
                path = _model_path()
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = max(1, (os.cpu_count() or 2) // 2)
                cls._instance = cls(ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"]))
            except Exception as e:  # no onnxruntime, no network, bad file...
                _log(f"background removal unavailable ({e.__class__.__name__}: {e}); using a framed card instead")
                cls._failed = True
            return cls._instance

    def mask(self, frame: np.ndarray) -> np.ndarray:
        """frame: HxWx3 uint8 -> HxW float32 in 0..1 (1 = subject)."""
        H, W = frame.shape[:2]
        small = np.asarray(Image.fromarray(frame).resize((320, 320), Image.BILINEAR), dtype=np.float32) / 255.0
        x = (small - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
        x = x.transpose(2, 0, 1)[None].astype(np.float32)
        pred = self.session.run(None, {self.input: x})[0][0, 0]
        lo, hi = float(pred.min()), float(pred.max())
        pred = (pred - lo) / (hi - lo + 1e-6)
        m = Image.fromarray((pred * 255).astype(np.uint8)).resize((W, H), Image.BILINEAR)
        return np.asarray(m, dtype=np.float32) / 255.0


def _model_path() -> Path:
    root = Path(os.environ.get("REEL_AGENT_DATA", Path.home() / ".reel-agent")) / "models"
    path = root / "u2netp.onnx"
    if not path.exists() or path.stat().st_size < 1_000_000:
        root.mkdir(parents=True, exist_ok=True)
        _log("downloading the background-removal model (4.5 MB, once)…")
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(MODEL_URL, tmp)
        tmp.replace(path)
    return path


# ---------------------------------------------------------------- compositing
def _soften(m: np.ndarray) -> np.ndarray:
    """Sharpen the model's soft mask into a clean matte with a slightly feathered edge."""
    return np.clip((m - 0.25) / 0.5, 0.0, 1.0)


def _card_layers(size) -> tuple[tuple[int, int], tuple[int, int], np.ndarray, Image.Image]:
    """Rounded card (with white border + soft shadow) for 'frame' mode."""
    W, H = size
    cw, ch = int(W * 0.80) // 2 * 2, int(H * 0.80) // 2 * 2
    x0, y0 = (W - cw) // 2, int((H - ch) * 0.42)
    r = int(W * 0.04)
    mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, cw - 1, ch - 1], r, fill=255)
    deco = Image.new("RGBA", size, (0, 0, 0, 0))
    sh = Image.new("L", size, 0)
    ImageDraw.Draw(sh).rounded_rectangle([x0 + 10, y0 + 24, x0 + cw + 10, y0 + ch + 24], r, fill=150)
    deco.putalpha(sh.filter(ImageFilter.GaussianBlur(W / 45)))
    b = max(4, W // 180)
    ImageDraw.Draw(deco).rounded_rectangle([x0 - b, y0 - b, x0 + cw + b, y0 + ch + b], r + b,
                                           fill=(255, 255, 255, 235))
    return (cw, ch), (x0, y0), np.asarray(mask, dtype=np.float32)[..., None] / 255.0, deco


class Compositor:
    """Shared per render: the backdrop and card layers are drawn once."""

    def __init__(self, style: str, mode: str, size: tuple[int, int], total: float):
        self.size, self.mode, self.total = size, mode, max(total, 1.0)
        self.style = style or "dreamy"
        self.bg = np.asarray(backdrop(self.style, size), dtype=np.uint8)
        self.card = _card_layers(size)
        self.seg = Segmenter.get() if mode == "replace" else None

    def background_at(self, t: float) -> np.ndarray:
        W, H = self.size
        bh, bw = self.bg.shape[:2]
        p = 0.5 + 0.5 * math.sin(t / self.total * math.pi - math.pi / 2)  # 0 -> 1, eased
        x = int((bw - W) * p)
        y = int((bh - H) * (0.5 + 0.3 * math.sin(t * 0.35)))
        return self.bg[y:y + H, x:x + W]

    def framed(self, frame: np.ndarray, t: float) -> np.ndarray:
        (cw, ch), (x0, y0), m, deco = self.card
        out = Image.fromarray(self.background_at(t).copy()).convert("RGBA")
        out.alpha_composite(deco)
        out = np.asarray(out.convert("RGB"), dtype=np.float32)
        small = np.asarray(Image.fromarray(frame).resize((cw, ch), Image.BILINEAR), dtype=np.float32)
        region = out[y0:y0 + ch, x0:x0 + cw]
        out[y0:y0 + ch, x0:x0 + cw] = small * m + region * (1 - m)
        return out.astype(np.uint8)

    def replaced(self, frame: np.ndarray, m: np.ndarray, t: float) -> np.ndarray:
        bg = self.background_at(t).astype(np.float32)
        a = m[..., None]
        return (frame.astype(np.float32) * a + bg * (1 - a)).astype(np.uint8)


def apply_background(seg: Path, comp: Compositor, t0: float, out: Path, label: str = "", every: int = 3) -> str:
    """Re-encode `seg` with the styled background. t0 = when the shot starts in the video.
    Returns the mode used for this shot ("replace" or "frame"). The subject is found every `every`
    frames (the model is the slow part) and the matte is smoothed in between."""
    W, H = comp.size
    step = W * H * 3
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(seg), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-i", str(seg), "-map", "0:v", "-map", "1:a?",
                            *encode.segment_args(), "-pix_fmt", "yuv420p",
                            "-c:a", "copy", str(out)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    procs.track(dec)
    procs.track(enc)
    mode = "replace" if comp.seg else "frame"
    prev = None
    k = 0
    try:
        while True:
            raw = dec.stdout.read(step)
            if len(raw) < step:
                break
            frame = np.frombuffer(raw, np.uint8).reshape(H, W, 3)
            t = t0 + k / FPS
            if mode == "replace":
                if k % every == 0 or prev is None:
                    m = _soften(comp.seg.mask(frame))
                    if k == 0 and not (0.02 < m.mean() < 0.95):
                        mode = "frame"      # no clear subject in this shot: show it on a card instead
                    prev = m if prev is None else 0.6 * m + 0.4 * prev
                if mode == "replace":
                    frame = comp.replaced(frame, prev, t)
            if mode == "frame":
                frame = comp.framed(frame, t)
            enc.stdin.write(np.ascontiguousarray(frame).tobytes())
            k += 1
        enc.stdin.close()
        code = enc.wait()
        dec.wait()
    finally:
        procs.untrack(dec)
        procs.untrack(enc)
    if code != 0:
        raise RuntimeError(f"styled background failed for {label}: " + enc.stderr.read().decode()[-400:])
    return mode


# ---------------------------------------------------------------- dolly zoom (vertigo)
def apply_vertigo(seg: Path, a: float, b: float, start: float, dur: float, strength: float, out: Path) -> None:
    """Between a and b seconds of the shot, the background zooms in while the subject keeps its size.
    start/dur = the whole move (it may span shots). Without the cut-out model it's a plain push-in."""
    from PIL import Image as _I
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", str(seg)], capture_output=True, text=True).stdout.strip().split(",")
    W, H = int(probe[0]), int(probe[1])
    step = W * H * 3
    seg_model = Segmenter.get()
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(seg), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-i", str(seg), "-map", "0:v", "-map", "1:a?",
                            *encode.segment_args(), "-pix_fmt", "yuv420p", "-c:a", "copy", str(out)],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    procs.track(dec)
    procs.track(enc)
    k, prev = 0, None
    try:
        while True:
            raw = dec.stdout.read(step)
            if len(raw) < step:
                break
            t = k / FPS
            if a <= t < b:
                frame = np.frombuffer(raw, np.uint8).reshape(H, W, 3)
                p = min(max((t - start) / max(dur, 0.1), 0.0), 1.0)
                e = p * p * (3 - 2 * p)
                back = min(1.0, (dur - (t - start)) / max(0.15 * dur, 0.05))   # ease back at the very end
                z = 1 + 0.35 * strength * e * max(back, 0) ** 2
                cw, ch = W / z, H / z
                box = ((W - cw) / 2, (H - ch) / 2, (W + cw) / 2, (H + ch) / 2)
                bg = np.asarray(_I.fromarray(frame).resize((W, H), _I.BILINEAR, box=box), dtype=np.float32)
                if seg_model is not None:
                    if k % 2 == 0 or prev is None:
                        m = _soften(seg_model.mask(frame))
                        prev = m if prev is None else 0.6 * m + 0.4 * prev
                    # hide the bigger copy of the subject in the zoomed background under a heavy blur
                    mz = np.asarray(_I.fromarray((prev * 255).astype(np.uint8)).resize((W, H), _I.BILINEAR, box=box),
                                    dtype=np.float32)[..., None] / 255
                    small = _I.fromarray(bg.astype(np.uint8)).resize((W // 8, H // 8), _I.BILINEAR)
                    soft = np.asarray(small.filter(ImageFilter.GaussianBlur(6)).resize((W, H), _I.BILINEAR),
                                      dtype=np.float32)
                    bg = soft * mz + bg * (1 - mz)
                    a_ = prev[..., None]
                    frame = frame.astype(np.float32) * a_ + bg * (1 - a_)
                else:
                    frame = bg
                raw = np.ascontiguousarray(frame.astype(np.uint8)).tobytes()
            enc.stdin.write(raw)
            k += 1
        enc.stdin.close()
        code = enc.wait()
        dec.wait()
    finally:
        procs.untrack(dec)
        procs.untrack(enc)
    if code != 0:
        raise RuntimeError("dolly zoom failed: " + enc.stderr.read().decode()[-400:])
