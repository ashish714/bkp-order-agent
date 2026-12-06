"""Match a reference video: measure its cuts, colour, length and mood, then edit like it.

One ffmpeg pass decodes the reference at low resolution: one branch finds the cuts
(scene changes), the other hands ~40 evenly spaced frames to numpy for the colour
and mood measurements. Results are cached next to the file.

What gets matched (plan.match):
  color  - brightness, contrast, saturation and tint (a per-channel YUV transfer)
  cuts   - the rhythm: where the reference cuts, stretched to the video's length
  length - the reference's duration (unless the user chose one)
  mood   - letterbox bars, black and white, film grain, vignette
  music  - use the reference's own soundtrack (only when asked)
"""
from __future__ import annotations

import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

ASPECTS = ("color", "cuts", "length", "mood", "music")
DEFAULT_ASPECTS = ["color", "cuts", "length", "mood"]
SIDE = 320              # analysis frames are SIDE x SIDE (aspect doesn't matter for the statistics)
SAMPLES = 40
SCENE = 0.3             # ffmpeg scene-change score that counts as a cut
MIN_SHOT = 0.35         # shorter "shots" are flashes; merged into their neighbour
STRENGTH = 0.85         # how far to pull our colours towards the reference (1 = all the way)
VERSION = 1

_cache: dict[str, "RefStyle"] = {}


@dataclass
class RefStyle:
    name: str
    duration: float
    cuts: list[float]                     # cut times (seconds) in the reference
    stats: dict                           # YUV mean / std of the picture (bars excluded)
    letterbox: bool = False
    bw: bool = False
    grain: bool = False
    vignette: bool = False
    has_audio: bool = False
    noise: float = 0.0                    # measured, for the record
    corner_ratio: float = 1.0
    version: int = VERSION

    @property
    def shot_lengths(self) -> list[float]:
        edges = [0.0] + self.cuts + [self.duration]
        return [round(b - a, 3) for a, b in zip(edges, edges[1:])]

    @property
    def average_shot(self) -> float:
        return self.duration / (len(self.cuts) + 1)

    def summary(self) -> str:
        n = len(self.cuts) + 1
        bits = [f"{self.duration:.0f}s", (f"{n} shots (about {self.average_shot:.1f}s each)" if n > 1 else "one continuous shot"),
                describe_color(self.stats)]
        bits += [w for w, on in (("letterbox bars", self.letterbox), ("black and white", self.bw),
                                 ("film grain", self.grain), ("vignette", self.vignette)) if on]
        return ", ".join(bits)


def is_reference_name(name: str) -> bool:
    """reference.mp4, ref.mov, ref_2.mp4, reference-video.mp4 ... (not 'refresh.mp4')."""
    return bool(re.match(r"(?i)^(ref|reference)(?=$|[ ._\-\d])", Path(name).stem + "."))


# ---------------------------------------------------------------- analysis
def _probe(path: Path) -> tuple[float, bool]:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                          "-of", "json", str(path)], capture_output=True, text=True)
    try:
        info = json.loads(out.stdout)
        dur = float(info["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError):
        raise ValueError(f"Couldn't read the reference video {path.name}.")
    audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    return dur, audio


def _decode(path: Path, duration: float) -> tuple[list[float], np.ndarray]:
    """One pass: scene-change times + SAMPLES frames as an (n, 3, SIDE, SIDE) uint8 YUV array."""
    rate = SAMPLES / max(duration, 1.0)
    graph = (f"[0:v]scale={SIDE}:{SIDE}:flags=area,split[a][b];"
             f"[a]select='gt(scene\\,{SCENE})',showinfo[cuts];"
             f"[b]fps={rate:.5f}:start_time=0.2,format=yuv444p[frames]")
    cmd = ["ffmpeg", "-v", "info", "-nostats", "-i", str(path), "-filter_complex", graph, "-an",
           "-map", "[cuts]", "-f", "null", "-",
           "-map", "[frames]", "-f", "rawvideo", "pipe:1"]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise ValueError(f"Couldn't read the reference video {path.name}.")
    cuts = [float(t) for t in re.findall(rb"pts_time:([0-9.]+)", proc.stderr)]
    size = 3 * SIDE * SIDE
    n = len(proc.stdout) // size
    frames = np.frombuffer(proc.stdout[: n * size], np.uint8).reshape(n, 3, SIDE, SIDE)
    return cuts, frames


def _clean_cuts(cuts: list[float], duration: float) -> list[float]:
    out: list[float] = []
    for t in sorted(cuts):
        if t < MIN_SHOT or t > duration - MIN_SHOT:
            continue
        if out and t - out[-1] < MIN_SHOT:
            continue  # a flash or a fast-moving shot: one cut is enough
        out.append(round(t, 3))
    return out


def _bars(Y: np.ndarray) -> tuple[int, int]:
    """Rows of black bar at the top and bottom (same in every frame)."""
    rows = Y.mean(axis=(0, 2))           # mean per row over all frames
    peak = Y.max(axis=(0, 2))
    dark = (rows < 24) & (peak < 40)
    top = int(np.argmin(dark)) if not dark.all() else 0
    bottom = int(np.argmin(dark[::-1])) if not dark.all() else 0
    return top, bottom


def _noise(Y: np.ndarray) -> float:
    """Noise / grain level: Immerkaer's estimate, taken in the flattest parts of each frame
    (grain is everywhere; texture such as grass or fabric is not, so it doesn't count)."""
    k = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.float32)
    vals = []
    for f in Y.astype(np.float32):
        h, w = f.shape
        if h < 16:
            continue
        acc = np.abs(sum(k[i, j] * f[i:h - 2 + i, j:w - 2 + j] for i in range(3) for j in range(3)))
        b = 8
        hh, ww = acc.shape[0] // b * b, acc.shape[1] // b * b
        blocks = acc[:hh, :ww].reshape(hh // b, b, ww // b, b).mean(axis=(1, 3)).ravel()
        lum = f[1:hh + 1, 1:ww + 1].reshape(hh // b, b, ww // b, b).mean(axis=(1, 3)).ravel()
        blocks = blocks[(lum > 30) & (lum < 225)]       # bars and clipped areas have no grain to see
        if len(blocks) >= 20:
            vals.append(np.sqrt(np.pi / 2) * np.percentile(blocks, 20) / 6)
    return float(np.median(vals)) if vals else 0.0


def yuv_stats(frames: np.ndarray) -> dict:
    """frames: (n, 3, h, w) YUV. Mean and spread of each plane."""
    f = frames.astype(np.float32)
    return {p: {"mean": round(float(f[:, i].mean()), 3), "std": round(float(f[:, i].std()), 3)}
            for i, p in enumerate("yuv")}


def analyze(path: str | Path) -> RefStyle:
    path = Path(path)
    st = path.stat()
    key = f"{path.resolve()}:{st.st_size}:{st.st_mtime_ns}"
    if key in _cache:
        return _cache[key]
    cache_file = path.with_name(f".{path.name}.ref.json")
    try:
        data = json.loads(cache_file.read_text())
        if data.get("key") == key and data["style"].get("version") == VERSION:
            ref = RefStyle(**data["style"])
            _cache[key] = ref
            return ref
    except (OSError, ValueError, KeyError, TypeError):
        pass

    duration, has_audio = _probe(path)
    cuts, frames = _decode(path, duration)
    if not len(frames):
        raise ValueError(f"Couldn't read any frames from the reference video {path.name}.")
    Y = frames[:, 0]
    top, bottom = _bars(Y)
    letterbox = top >= SIDE * 0.05 and bottom >= SIDE * 0.05
    pic = frames[:, :, top:SIDE - bottom or SIDE] if letterbox else frames
    stats = yuv_stats(pic)
    chroma = np.abs(pic[:, 1:].astype(np.float32) - 128).mean()
    bw = chroma < 2.5

    # vignette: corners clearly darker than the centre, on average over the whole video
    py = pic[:, 0].astype(np.float32)
    h, w = py.shape[1:]
    c = max(4, min(h, w) // 8)
    corners = np.mean([py[:, :c, :c].mean(), py[:, :c, -c:].mean(), py[:, -c:, :c].mean(), py[:, -c:, -c:].mean()])
    centre = py[:, h // 2 - c:h // 2 + c, w // 2 - c:w // 2 + c].mean()
    corner_ratio = float((corners - 16) / max(centre - 16, 1.0))
    noise = _noise(pic[:, 0])

    ref = RefStyle(name=path.name, duration=round(duration, 3), cuts=_clean_cuts(cuts, duration),
                   stats=stats, letterbox=bool(letterbox), bw=bool(bw), grain=noise > 3.2,
                   vignette=corner_ratio < 0.55, has_audio=has_audio, noise=round(noise, 2),
                   corner_ratio=round(corner_ratio, 3))
    _cache[key] = ref
    try:
        cache_file.write_text(json.dumps({"key": key, "style": asdict(ref)}))
    except OSError:
        pass
    return ref


def describe_color(stats: dict) -> str:
    y, u, v = (stats[p]["mean"] for p in "yuv")
    ys = stats["y"]["std"]
    chroma = (stats["u"]["std"] + stats["v"]["std"]) / 2
    words = []
    words.append("dark" if y < 80 else "bright" if y > 150 else "")
    words.append("contrasty" if ys > 62 else "flat" if ys < 35 else "")
    warm = (v - 128) - (u - 128)
    words.append("warm" if warm > 8 else "cool" if warm < -8 else "")
    if abs(u - 128) < 6 and v - 128 < -4:
        words.append("green-tinted")
    words.append("muted" if chroma < 6 else "colourful" if chroma > 16 else "")
    words = [w for w in words if w]
    return (" ".join(words) + " colour") if words else "neutral colour"


# ---------------------------------------------------------------- applying it
def frame_stats(paths: list[Path], max_files: int = 24) -> dict | None:
    """YUV stats of our own rendered shots (framed as they'll be seen): a few frames from each."""
    if not paths:
        return None
    pick = [paths[int(i)] for i in np.linspace(0, len(paths) - 1, min(len(paths), max_files))]
    size = 3 * SIDE * SIDE

    def grab(p: Path):
        out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-vf",
                              f"select='not(mod(n\\,20))',scale={SIDE}:{SIDE}:flags=area,format=yuv444p",
                              "-fps_mode", "passthrough", "-frames:v", "4", "-f", "rawvideo", "pipe:1"],
                             capture_output=True).stdout
        n = len(out) // size
        return np.frombuffer(out[:n * size], np.uint8).reshape(n, 3, SIDE, SIDE) if n else None

    with ThreadPoolExecutor(max_workers=4) as pool:
        frames = [f for f in pool.map(grab, pick) if f is not None]
    return yuv_stats(np.concatenate(frames)) if frames else None


def color_filter(src: dict, ref: dict, strength: float = STRENGTH) -> str:
    """A lutyuv filter that moves our picture's mean and spread to the reference's, per plane."""
    exprs = {}
    for p, (lo, hi) in (("y", (0.6, 1.6)), ("u", (0.4, 2.2)), ("v", (0.4, 2.2))):
        ms, ss = src[p]["mean"], max(src[p]["std"], 1.0)
        mr, sr = ref[p]["mean"], max(ref[p]["std"], 0.5)
        k = 1 + strength * (min(max(sr / ss, lo), hi) - 1)
        m = ms + strength * (mr - ms)
        exprs[p] = f"clip((val-{ms:.2f})*{k:.4f}+{m:.2f}\\,0\\,255)"
    return f"lutyuv=y='{exprs['y']}':u='{exprs['u']}':v='{exprs['v']}'"


def rhythm(ref: RefStyle, duration: float, count: int | None = None) -> list[float]:
    """Shot lengths that follow the reference's cuts, stretched to `duration`.

    With `count` (fewer shots available than the reference has), keep an evenly
    spread subset of its cuts so the fast and slow parts stay where they were."""
    scale = duration / ref.duration
    cuts = [c * scale for c in ref.cuts]
    cuts = [c for c in cuts if MIN_SHOT <= c <= duration - MIN_SHOT]
    merged: list[float] = []
    for c in cuts:
        if not merged or c - merged[-1] >= MIN_SHOT:
            merged.append(c)
    cuts = merged
    if count is not None and count - 1 < len(cuts):
        if count <= 1:
            cuts = []
        else:
            idx = np.round(np.linspace(0, len(cuts) - 1, count - 1)).astype(int)
            cuts = [cuts[i] for i in sorted(set(idx))]
    edges = [0.0] + cuts + [duration]
    return [round(b - a, 3) for a, b in zip(edges, edges[1:])]


def apply_rhythm(shots: list, ref: RefStyle, duration: float, overlap: float) -> list:
    """Give the shots the reference's lengths (in order). Each shot also gets half of each
    neighbouring transition so the cuts land where the reference's do."""
    from .media import Shot
    lengths = rhythm(ref, duration, len(shots))
    shots = shots[: len(lengths)]
    n = len(shots)
    out = []
    for i, (s, L) in enumerate(zip(shots, lengths)):
        L = L + overlap * ((i > 0) + (i < n - 1)) / 2
        start = s.start
        if s.asset.kind == "video":
            need = L * s.speed
            if start + need > s.asset.duration:
                start = max(0.0, s.asset.duration - need)
            if need > s.asset.duration:     # clip too short for this slot: as long as it can be
                L = max(s.asset.duration / s.speed, 0.4)
        out.append(Shot(s.asset, round(L, 3), round(start, 3), s.speed, s.zoom, s.focus))
    return out


def adjust_plan(plan, ref: RefStyle, user_set: set[str] | frozenset = frozenset()):
    """The plan to render with: the reference's length, transitions and mood, where the user
    didn't choose otherwise. Colour and cuts are applied while rendering."""
    from .plan import EditPlan
    match = set(plan.match)
    d = plan.to_dict()
    if ("length" in match or "music" in match) and "duration" not in user_set:
        d["duration"] = ref.duration
    if "cuts" in match and "transition" not in user_set and d["transition"] == "auto":
        d["transition"] = "cut"
    if "mood" in match:
        fx = list(d["effects"])
        for on, e in ((ref.letterbox, "letterbox"), (ref.grain, "grain"), (ref.vignette, "vignette")):
            if on and e not in fx:
                fx.append(e)
        d["effects"] = fx
        if ref.bw and "look" not in user_set:
            d["look"] = "bw"
    if "color" in match and "look" not in user_set and not (ref.bw and "mood" in match):
        d["look"] = "natural"   # the colour comes from the reference instead
    return EditPlan.from_dict(d)
