"""Render an EditPlan + shots into an MP4 with ffmpeg.

1. build_timeline(): decide each cut's transition and overlap, optionally move
   cuts onto the music's beats, and work out where every shot starts.
2. render():
   a. each shot becomes a short normalised clip (size, 30 fps, look, speed,
      reverse, mirror, blur-fill, its own audio if kept);
   b. custom transitions (spin, flip, whip...) are drawn as short clips;
   c. one final ffmpeg pass joins everything, applies effects, lays the text
      on top and mixes the audio.
"""
from __future__ import annotations

import shutil

import numpy as np
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from . import encode, overlays, procs
from .beats import Beats, detect_beats, fit_lengths_to_beats
from .effects import blend_effects, final_effects, glow_graph, look_and_adjust, loop_graph, moves_graph, pulse_graph
from .media import WORKERS, Shot
from .plan import CUSTOM_TRANSITIONS, NATIVE_TRANSITIONS, EditPlan
from .transitions import render_custom

FPS = 30
MIN_REF_SHOT = 0.4   # shortest average shot when following a reference's cuts
END_CARD_SECONDS = 2.6
END_TRANS = 0.4
MIX = ["slide_left", "zoom_in", "whip_left", "flash", "spin", "push_up", "glitch", "cube_left", "fade"]

# kept for older imports
from .effects import LOOK_FILTERS  # noqa: E402,F401


class RenderError(RuntimeError):
    pass


def _log(msg: str) -> None:
    print(f"[reel] {msg}", flush=True)


def _run(cmd: list[str]) -> None:
    res = procs.run(cmd)
    if res.returncode != 0:
        tail = "\n".join(res.stderr.strip().splitlines()[-15:])
        raise RenderError(f"ffmpeg failed:\n{tail}")


def describe_extras(plan: EditPlan, tl: "Timeline") -> str:
    """One line listing the settings that cost render time, so it's easy to see what's on."""
    kinds = sorted({k for k in tl.kinds[1:] if k})
    drawn = [k for k in kinds if k in CUSTOM_TRANSITIONS]
    bits = [f"look={plan.look}", "transitions=" + (",".join(kinds) or "none")]
    if drawn:
        bits.append("drawn=" + ",".join(drawn))
    if plan.effects:
        bits.append("effects=" + ",".join(plan.effects))
    if plan.moves:
        bits.append("moves=" + ",".join(f"{m['move']}@{m['at']:g}s" for m in plan.moves))
    if plan.background_mode != "keep":
        bits.append(f"background={plan.style or 'dreamy'}:{plan.background_mode}")
    if plan.fit == "blur":
        bits.append("blur-fill")
    if plan.keep_audio:
        bits.append("clip-sound")
    if plan.beat_sync:
        bits.append("beat-sync" + ("" if tl.beats else "(no beat found)"))
    if plan.text_animation != "fade":
        bits.append(f"text={plan.text_animation}")
    if any(v != 1.0 for v in plan.clip_speeds.values()) or plan.speed != 1.0:
        bits.append("speed")
    if plan.audio_overlap:
        bits.append(f"{plan.audio_overlap}-cut")
    if plan.loop:
        bits.append("loop")
    if plan.speed_ramp or plan.ramp_files:
        bits.append("speed-ramp")
    if plan.interpolate:
        bits.append("smooth-slowmo(slow)")
    if plan.reverse_files or plan.mirror_files:
        bits.append("reverse/mirror")
    return " ".join(bits)


def _frames(seconds: float) -> int:
    return max(1, round(seconds * FPS))


# ---------------------------------------------------------------- timeline
@dataclass
class Timeline:
    shots: list[Shot]
    kinds: list[str | None]          # kinds[i] = transition into shot i (kinds[0] is None)
    overlaps: list[float]            # overlaps[i] = seconds shared by shot i-1 and shot i
    starts: list[float]
    montage: float
    total: float
    beats: Beats | None = None
    end_card: bool = True
    continuous: bool = False          # one clip playing in real time (smart cuts)
    audio_clip: tuple | None = None   # (path, start): the clip's own sound as one continuous track

    @property
    def cuts(self) -> list[dict]:
        """Every cut: number (1-based), time on the video, transition, files either side."""
        return [{"cut": i, "at": round(self.starts[i] + self.overlaps[i] / 2, 2),
                 "transition": self.kinds[i], "from": self.shots[i - 1].asset.name,
                 "to": self.shots[i].asset.name} for i in range(1, len(self.shots))]

    def __getitem__(self, key):  # backwards compatible: timeline(...)["total"]
        return {"starts": self.starts, "montage": self.montage, "total": self.total,
                "trans": max(self.overlaps[1:] or [0.0])}[key]


def _resolve_kinds(n: int, plan: EditPlan, approx_cut_times: list[float],
                   continuous: bool = False) -> list[str | None]:
    kinds: list[str | None] = [None]
    for i in range(1, n):
        k = plan.transition
        if k == "auto":
            k = "cut" if continuous else "fade"
        if k == "mixed":
            k = MIX[(i - 1) % len(MIX)]
        kinds.append(k)
    for c in plan.cut_transitions:
        if "cut" in c and 1 <= c["cut"] < n:
            kinds[c["cut"]] = c["transition"]
        elif "at" in c and n > 1:
            i = min(range(1, n), key=lambda j: abs(approx_cut_times[j - 1] - c["at"]))
            kinds[i] = c["transition"]
    return [("fade" if k in ("mixed", "auto") else k) for k in kinds]


def build_timeline(shots: list[Shot], plan: EditPlan, music: str | None = None,
                   continuous: tuple | None = None) -> Timeline:
    """continuous = (clip_start, beats) when the shots are consecutive pieces of one clip
    (smart cuts). Their source times then follow the output clock exactly."""
    n = len(shots)
    T = _frames(plan.transition_duration) / FPS
    is_cont = continuous is not None
    default_cut = plan.transition == "cut" or (plan.transition == "auto" and is_cont)

    # approximate cut times with the default transition, to resolve "at 15s" requests
    approx, pos = [], 0.0
    for s in shots[:-1]:
        pos += s.length - (0 if default_cut else T)
        approx.append(pos + (0 if default_cut else T / 2))
    if is_cont:  # piece lengths are exact segment lengths here
        approx = list(np.cumsum([s.length for s in shots[:-1]]))
    kinds = _resolve_kinds(n, plan, approx, is_cont)
    overlaps = [0.0] + [0.0 if k == "cut" else T for k in kinds[1:]]

    lengths = [s.length for s in shots]
    beats = None
    if is_cont:
        # each piece gets half of each neighbouring transition, so cuts stay where they were planned
        lengths = [L + overlaps[i] / 2 + (overlaps[i + 1] / 2 if i + 1 < n else 0) for i, L in enumerate(lengths)]
        beats = continuous[1]
    else:
        min_len = []
        for i in range(n):
            need = overlaps[i] + (overlaps[i + 1] if i + 1 < n else (END_TRANS if plan.show_end_card else 0)) + 0.25
            min_len.append(need)
            lengths[i] = max(lengths[i], need)
        wants_beats = plan.beat_sync or {"pulse_on_beat", "flash_on_beat"} & set(plan.effects)
        if music and wants_beats:
            try:
                beats = detect_beats(music)
            except Exception:
                beats = None
            if beats and beats.confidence < 0.4:  # no clear beat: keep normal pacing
                beats = None
        if beats and plan.beat_sync and n > 1:
            lengths = fit_lengths_to_beats(lengths, overlaps, beats, min_len)

    shots = [Shot(s.asset, round(L, 3), s.start, s.speed, s.zoom, s.focus) for s, L in zip(shots, lengths)]
    starts, pos = [], 0.0
    for i, s in enumerate(shots):
        starts.append(round(pos, 3))
        nxt = overlaps[i + 1] if i + 1 < n else 0.0
        pos += s.length - nxt
    montage = pos
    total = montage + (END_CARD_SECONDS - END_TRANS if plan.show_end_card else 0.0)

    audio_clip = None
    if is_cont:
        clip_start = continuous[0]
        for i, s in enumerate(shots):          # source time = output time + clip_start
            s.start = round(clip_start + starts[i], 3)
        if not music or plan.keep_audio:
            audio_clip = (shots[0].asset.path, clip_start)
    return Timeline(shots, kinds, overlaps, starts, round(montage, 3), round(total, 3), beats,
                    plan.show_end_card, is_cont, audio_clip)


def prepare_timeline(assets, plan: EditPlan, music: str | None = None, ref=None) -> Timeline:
    """Pick the shots and build the timeline. One clip (or continuous=True) -> smart cuts.
    ref (a reference.RefStyle) with "cuts" in plan.match: cut where the reference cuts."""
    from .media import pick_shots
    from .smartcut import continuous_shots
    usable = [a for a in assets if a.kind == "photo" or a.duration >= 0.6]
    videos = [a for a in usable if a.kind == "video"]
    cont = plan.continuous
    if cont is None:
        cont = len(usable) == 1 and len(videos) == 1
    if cont and videos:
        clip = max(videos, key=lambda a: a.duration)
        shots, clip_start, beats = continuous_shots(clip, plan, music)
        return build_timeline(shots, plan, music, continuous=(clip_start, beats))
    if ref is not None and "cuts" in plan.match:
        from .reference import apply_rhythm, rhythm
        avg = plan.duration / len(rhythm(ref, plan.duration))
        T = 0.0 if plan.transition == "cut" else _frames(plan.transition_duration) / FPS
        shots = apply_rhythm(pick_shots(assets, plan, target_len=max(avg, MIN_REF_SHOT)), ref, plan.duration, T)
        return build_timeline(shots, plan, music)
    return build_timeline(pick_shots(assets, plan), plan, music)


def timeline(shots: list[Shot], plan: EditPlan, music: str | None = None) -> Timeline:
    return build_timeline(shots, plan, music)


# ---------------------------------------------------------------- per-shot clips
def _cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    return ImageOps.fit(img, size, Image.LANCZOS, centering=(0.5, 0.45))


def _blur_fill(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    bg = _cover(img, size).filter(ImageFilter.GaussianBlur(40))
    bg = ImageEnhance.Brightness(bg).enhance(0.7)
    fg = ImageOps.contain(img, size, Image.LANCZOS)
    bg.paste(fg, ((size[0] - fg.width) // 2, (size[1] - fg.height) // 2))
    return bg


def _photo_segment(shot: Shot, idx: int, plan: EditPlan, out: Path, tmp: Path) -> None:
    W, H = plan.size
    n = _frames(shot.length)
    big = tmp / f"photo_{idx}.png"
    with Image.open(shot.asset.path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        if shot.asset.name in plan.mirror_files:
            im = ImageOps.mirror(im)
        k = 2 if W * H <= 1920 * 1080 else 1.5
        cs = (int(W * k) // 2 * 2, int(H * k) // 2 * 2)
        canvas = _blur_fill(im, cs) if plan.fit == "blur" else _cover(im, cs)
        canvas.save(big)
    motions = [
        f"z='1+0.12*on/{n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
        f"z='1.15':x='(iw-iw/zoom)*on/{n}':y='ih/2-(ih/zoom/2)'",
        f"z='1.14-0.12*on/{n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'",
        f"z='1.15':x='(iw-iw/zoom)*(1-on/{n})':y='(ih-ih/zoom)*(0.6-0.2*on/{n})'",
    ]
    vf = f"zoompan={motions[idx % len(motions)]}:d={n}:s={W}x{H}:fps={FPS},{look_and_adjust(plan)},setsar=1,format=yuv420p"
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(big), "-vf", vf, "-frames:v", str(n),
          *encode.segment_args(), str(out)])


def _atempo(speed: float) -> str:
    parts, s = [], speed
    while s < 0.5:
        parts.append("atempo=0.5"); s /= 0.5
    while s > 2.0:
        parts.append("atempo=2.0"); s /= 2.0
    parts.append(f"atempo={s:.4f}")
    return ",".join(parts)


def _has_audio(path: Path) -> bool:
    res = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return bool(res.stdout.strip())


def _crop_expr(shot: Shot, W: int, H: int) -> str:
    """Scale-and-crop for a framing: zoom 1 = the whole (cover-cropped) frame."""
    z = shot.zoom
    if z <= 1.001:
        return f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    zw, zh = int(W * z) // 2 * 2, int(H * z) // 2 * 2
    fx, fy = shot.focus
    x = f"clip((iw-{zw})/2+{fx * zw - W / 2:.1f},0,iw-{W})"
    y = f"clip((ih-{zh})/2+{fy * zh - H / 2:.1f},0,ih-{H})"
    return f"scale={zw}:{zh}:force_original_aspect_ratio=increase,crop={W}:{H}:x='{x}':y='{y}'"


# speed ramps: (point along the shot 0..1, speed multiplier); sampled smoothly in between
RAMP_CURVES = {
    "fast_slow_fast": [(0.0, 2.2), (0.3, 2.2), (0.42, 0.3), (0.62, 0.3), (0.74, 2.2), (1.0, 2.2)],
    "fast_slow": [(0.0, 2.2), (0.35, 2.2), (0.55, 0.3), (1.0, 0.3)],
    "slow_fast": [(0.0, 0.3), (0.4, 0.3), (0.6, 2.2), (1.0, 2.2)],
}


def ramp_timing(curve: str, length: float, base: float, steps: int = 16) -> tuple[str, float]:
    """setpts expression mapping source time to output time, and the source seconds used."""
    pts = RAMP_CURVES[curve]
    us = [(i + 0.5) / steps for i in range(steps)]
    speeds = [base * float(np.interp(u, [p[0] for p in pts], [p[1] for p in pts])) for u in us]
    seg_out = length / steps
    src_edges, out_edges = [0.0], [0.0]
    for v in speeds:
        src_edges.append(src_edges[-1] + seg_out * v)
        out_edges.append(out_edges[-1] + seg_out)
    expr = f"{out_edges[-2]:.4f}+(S-{src_edges[-2]:.4f})/{speeds[-1]:.4f}"
    for i in range(steps - 2, -1, -1):
        expr = (f"if(lt(S,{src_edges[i + 1]:.4f}),{out_edges[i]:.4f}+(S-{src_edges[i]:.4f})/{speeds[i]:.4f},"
                f"{expr})")
    return expr.replace("S", "(T-STARTT)"), src_edges[-1]


def _video_segment(shot: Shot, plan: EditPlan, out: Path, own_audio: bool = True) -> bool:
    """Returns True if the segment carries the clip's own audio."""
    W, H = plan.size
    n = _frames(shot.length)
    speed = shot.speed
    # speed ramps change timing inside the shot, so not with smart cuts (one clip in real time)
    ramp = plan.ramp_for(shot.asset.name) if own_audio else ""
    src_len = shot.length * speed + 0.15
    pre = []
    if shot.asset.name in plan.reverse_files:
        pre.append("reverse")
    if shot.asset.name in plan.mirror_files:
        pre.append("hflip")
    if ramp:
        expr, used = ramp_timing(ramp, shot.length, speed)
        src_len = used + 0.15
        pre.append(f"setpts='({expr})/TB'")
    else:
        pre.append(f"setpts=PTS/{speed}")
    pre = ",".join(pre)
    smooth = ""
    if plan.interpolate and (speed < 0.95 or ramp):
        # optical-flow in-between frames so slow motion is smooth instead of repeated frames
        smooth = f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,"
    tail = (f"{smooth}fps={FPS},{look_and_adjust(plan)},setsar=1,format=yuv420p,"
            f"tpad=stop_mode=clone:stop_duration=2")
    if plan.fit == "blur":
        fc = (f"[0:v]{pre},split[a][b];"
              f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},gblur=sigma=30,eq=brightness=-0.12[bg];"
              f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{tail}[v]")
    else:
        fc = f"[0:v]{pre},{_crop_expr(shot, W, H)},{tail}[v]"
    keep = own_audio and plan.keep_audio and not ramp and _has_audio(shot.asset.path)
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{shot.start:.3f}", "-t", f"{src_len:.3f}",
           "-i", str(shot.asset.path), "-filter_complex", fc, "-map", "[v]", "-frames:v", str(n)]
    if keep:
        af = ("areverse," if shot.asset.name in plan.reverse_files else "") + \
             f"{_atempo(speed)},apad,atrim=0:{shot.length:.3f},aresample=44100"
        cmd += ["-map", "0:a:0", "-af", af, "-c:a", "aac", "-b:a", encode.audio_bitrate()]
    else:
        cmd += ["-an"]
    _run(cmd + [*encode.segment_args(), str(out)])
    return keep


def _still_segment(png: Path, seconds: float, out: Path) -> None:
    _run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(png),
          "-frames:v", str(_frames(seconds)), "-vf", "setsar=1,format=yuv420p",
          *encode.segment_args(), str(out)])


# ---------------------------------------------------------------- text layers
def _text_layers(tl: Timeline, plan: EditPlan, tmp: Path, font_path) -> list[tuple[Path, float, float, str]]:
    size = plan.size
    layers: list[tuple[Path, float, float, str]] = []
    montage = tl.montage
    anim = plan.text_animation

    def add_text(text, a, b, role, position, key):
        b = min(b, tl.total - 0.05)
        if b - a < 0.4:
            return
        if anim in ("words", "typewriter"):
            words = text.split()
            steps = len(words) if anim == "words" else min(len(text), 14)
            reveal = min(0.9, (b - a) * 0.5)
            for k in range(1, steps + 1):
                kw = {"visible_words": k} if anim == "words" else {"visible_chars": round(len(text) * k / steps)}
                png = overlays.text_png(size, text, tmp / f"{key}_{k}.png", role, plan.text_style, position,
                                        plan.brand_color, font_path, **kw)
                start = a + reveal * (k - 1) / steps
                end = a + reveal * k / steps if k < steps else b
                layers.append((png, start, end, "fadeout" if k == steps else "none"))
        else:
            png = overlays.text_png(size, text, tmp / f"{key}.png", role, plan.text_style, position,
                                    plan.brand_color, font_path)
            layers.append((png, a, b, anim))

    if plan.title:
        add_text(plan.title, 0.15, min(2.6, montage - 0.3), "title", "center", "title")
    if plan.price or (plan.product and not plan.title):
        start = tl.starts[1] if len(tl.shots) > 1 else 1.0
        png = overlays.price_tag(size, plan.product, plan.price, plan.brand_color, plan.text_color,
                                 tmp / "price.png", font_path)
        layers.append((png, max(start, 2.4), montage - 0.1, "fade"))
    n = len(tl.shots)
    if plan.captions and n > 2:
        middle = list(range(1, n - 1))
        caps = plan.captions[:len(middle)]
        for k, text in enumerate(caps):
            i = middle[round(k * (len(middle) - 1) / max(len(caps) - 1, 1))]
            a = tl.starts[i] + tl.overlaps[i] + 0.1
            b = tl.starts[i] + tl.shots[i].length - (tl.overlaps[i + 1] if i + 1 < n else 0) - 0.15
            add_text(text, a, b, "caption", plan.caption_position, f"cap{k}")
    for k, t in enumerate(plan.texts):
        add_text(t["text"], t["at"], t["at"] + t["duration"], "caption", t["position"], f"txt{k}")
    return layers


# ---------------------------------------------------------------- main
def render(shots: list[Shot] | Timeline, plan: EditPlan, out_path: str | Path, music: str | None = None,
           logo: str | None = None, font_path: str | None = None, keep_temp: bool = False, ref=None) -> Path:
    if not shutil.which("ffmpeg"):
        raise RenderError("ffmpeg is not installed. Mac: `brew install ffmpeg`. Windows: `winget install ffmpeg`.")
    tl = shots if isinstance(shots, Timeline) else build_timeline(shots, plan, music)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="reel_"))
    size = plan.size
    encode.configure(plan)
    grade = ""      # matching a reference: its colour, then the look, added to every shot in the final pass
    if ref is not None and "color" in plan.match:
        final_look = look_and_adjust(plan)
        plan = replace(plan)                      # don't touch the caller's plan
        plan.defer_look = True
    render.background_modes = []  # what each shot ended up with (replace / frame), for the chat reply
    try:
        # a. per-shot clips
        t0 = time.time()
        _log(f"rendering {len(tl.shots)} shots, {tl.total:.1f}s video")
        _log("using: " + describe_extras(plan, tl))
        comp = None
        if plan.background_mode != "keep":
            from .backgrounds import Compositor
            comp = Compositor(plan.style, plan.background_mode, size, tl.montage)
        bg_modes: list[str] = []

        def make_seg(i: int) -> tuple[Path, bool]:
            ts = time.time()
            shot = tl.shots[i]
            seg = tmp / f"seg_{i:03d}.mp4"
            if shot.asset.kind == "photo":
                _photo_segment(shot, i, plan, seg, tmp)
                has = False
            else:
                has = _video_segment(shot, plan, seg, own_audio=not tl.continuous)
            for mv in plan.moves:
                if mv["move"] != "vertigo":
                    continue
                a = max(mv["at"], tl.starts[i]) - tl.starts[i]
                b = min(mv["at"] + mv["duration"], tl.starts[i] + shot.length) - tl.starts[i]
                if b - a > 0.2:
                    from .backgrounds import apply_vertigo
                    vz = tmp / f"seg_{i:03d}_vz.mp4"
                    apply_vertigo(seg, a, b, mv["at"] - tl.starts[i], mv["duration"], mv["strength"], vz)
                    seg = vz
            if comp is not None:
                from .backgrounds import apply_background
                styled = tmp / f"seg_{i:03d}_bg.mp4"
                every = 6 if shot.asset.kind == "photo" else 3   # photos only drift slowly
                bg_modes.append(apply_background(seg, comp, tl.starts[i], styled, shot.asset.name, every))
                seg = styled
            _log(f"shot {i + 1}/{len(tl.shots)} {shot.asset.name}: {time.time() - ts:.1f}s")
            return seg, has

        # several shots at once: zoompan and decoding are mostly single-threaded
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            done = list(pool.map(make_seg, range(len(tl.shots))))
        render.background_modes = bg_modes
        segs = [d[0] for d in done]
        seg_audio = [d[1] for d in done]
        if getattr(plan, "defer_look", False):
            from .reference import color_filter, frame_stats
            src_stats = frame_stats(segs)
            grade = "," + (color_filter(src_stats, ref.stats) + "," if src_stats else "") + final_look + ",format=yuv420p"
            _log(f"matching the colour of {ref.name}")
        _log(f"all shots ready: {time.time() - t0:.1f}s")
        lens = [s.length for s in tl.shots]

        # b. custom transitions
        n = len(segs)
        cut_start = [0.0] * n
        cut_end = [0.0] * n
        tcs: dict[int, Path] = {}
        for i in range(1, n):
            if tl.kinds[i] in CUSTOM_TRANSITIONS:
                T = tl.overlaps[i]
                tc = tmp / f"tc_{i:03d}.mp4"
                ts = time.time()
                render_custom(tl.kinds[i], segs[i - 1], lens[i - 1], segs[i], T, size, tc)
                _log(f"transition {i} ({tl.kinds[i]}): {time.time() - ts:.1f}s")
                tcs[i] = tc
                cut_end[i - 1] += T
                cut_start[i] += T

        # c. inputs
        cmd = ["ffmpeg", "-v", "error", "-y"]
        for seg in segs:
            cmd += ["-i", str(seg)]
        idx = n
        end_idx = None
        if plan.show_end_card:
            png = overlays.end_card(size, plan, tmp / "end.png", logo=logo, font_path=font_path)
            end_seg = tmp / "seg_end.mp4"
            _still_segment(png, END_CARD_SECONDS, end_seg)
            cmd += ["-i", str(end_seg)]
            end_idx, idx = idx, idx + 1
        tc_idx = {}
        for i, tc in tcs.items():
            cmd += ["-i", str(tc)]
            tc_idx[i], idx = idx, idx + 1
        layers = _text_layers(tl, plan, tmp, font_path)
        layer_idx, layer_pos = [], []
        for png, a, b, _ in layers:
            # crop each full-frame text image to its text, so overlay only touches those pixels
            with Image.open(png) as im:
                box = im.getchannel("A").getbbox() or (0, 0, 2, 2)
                x0, y0 = box[0] // 2 * 2, box[1] // 2 * 2
                x1, y1 = min(im.width, (box[2] + 1) // 2 * 2), min(im.height, (box[3] + 1) // 2 * 2)
                im.crop((x0, y0, max(x1, x0 + 2), max(y1, y0 + 2))).save(png)
            layer_pos.append((x0, y0))
            # the layer only exists for its own seconds, not the whole video
            cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{max(b - a, 0.1) + 0.05:.3f}", "-i", str(png)]
            layer_idx.append(idx); idx += 1
        music_idx = None
        if music:
            cmd += ["-stream_loop", "-1", "-i", str(music)]
            music_idx, idx = idx, idx + 1
        clip_audio_idx = None
        if tl.audio_clip and _has_audio(Path(tl.audio_clip[0])):
            cmd += ["-ss", f"{tl.audio_clip[1]:.3f}", "-i", str(tl.audio_clip[0])]
            clip_audio_idx, idx = idx, idx + 1

        # overlays (light leaks, particles...) and blur masks (tilt-shift...)
        fx_inputs: dict[str, int] = {}
        from .fxlayers import OVERLAYS, blur_mask, make_overlay
        for kind in plan.effects:
            if kind in OVERLAYS:
                ts = time.time()
                path = make_overlay(kind, size, tmp / f"ov_{kind}.mp4")
                _log(f"overlay {kind}: {time.time() - ts:.1f}s")
                cmd += ["-stream_loop", "-1", "-i", str(path)]
                fx_inputs[f"overlay:{kind}"], idx = idx, idx + 1
            elif kind in ("tilt_shift", "cinematic_blur"):
                path = blur_mask(kind, size, tmp / f"mask_{kind}.png")
                cmd += ["-loop", "1", "-framerate", str(FPS), "-i", str(path)]
                fx_inputs[f"mask:{kind}"], idx = idx, idx + 1

        # J-cut / L-cut: take each clip's sound straight from the source, a little longer
        overlap_audio: dict[int, tuple[int, float, float]] = {}
        if plan.audio_overlap and plan.keep_audio and not tl.continuous:
            OV = 0.6
            for i, has in enumerate(seg_audio):
                sh = tl.shots[i]
                if (not has or abs(sh.speed - 1) > 0.01 or sh.asset.name in plan.reverse_files
                        or plan.ramp_for(sh.asset.name)):
                    continue
                pre = OV if plan.audio_overlap == "j" and i > 0 else 0.0
                post = OV if plan.audio_overlap == "l" and i < n - 1 else 0.0
                s0 = sh.start + cut_start[i] - pre
                if s0 < 0:
                    pre, s0 = pre + s0, 0.0
                dur = lens[i] - cut_start[i] - cut_end[i] + pre + post
                cmd += ["-ss", f"{s0:.3f}", "-t", f"{dur:.3f}", "-vn", "-i", str(sh.asset.path)]
                overlap_audio[i], idx = (idx, pre, dur), idx + 1

        # d. video chain
        parts = []

        def src(k: int, L: float, s0: float, e0: float) -> str:
            lab = f"[s{k}]"
            parts.append(f"[{k}:v]trim=start={s0:.4f}:end={L - e0:.4f},setpts=PTS-STARTPTS,fps={FPS},settb=1/{FPS}"
                         f"{grade}{lab}")
            return lab

        cur = src(0, lens[0], cut_start[0], cut_end[0])
        acc = lens[0] - cut_start[0] - cut_end[0]
        for i in range(1, n):
            nxt = src(i, lens[i], cut_start[i], cut_end[i])
            Li = lens[i] - cut_start[i] - cut_end[i]
            kind = tl.kinds[i]
            out = f"[j{i}]"
            if kind == "cut":
                parts.append(f"{cur}{nxt}concat=n=2:v=1:a=0,settb=1/{FPS}{out}")
                acc += Li
            elif kind in CUSTOM_TRANSITIONS:
                tcl = f"[tc{i}]"
                parts.append(f"[{tc_idx[i]}:v]fps={FPS},setpts=PTS-STARTPTS,settb=1/{FPS}{grade}{tcl}")
                parts.append(f"{cur}{tcl}{nxt}concat=n=3:v=1:a=0,settb=1/{FPS}{out}")
                acc += tl.overlaps[i] + Li
            else:
                T = tl.overlaps[i]
                parts.append(f"{cur}{nxt}xfade=transition={NATIVE_TRANSITIONS[kind]}:duration={T:.4f}"
                             f":offset={acc - T:.4f}{out}")
                acc = acc - T + Li
            cur = out
        if end_idx is not None:
            parts.append(f"[{end_idx}:v]fps={FPS},setpts=PTS-STARTPTS,settb=1/{FPS}[endv]")
            parts.append(f"{cur}[endv]xfade=transition=fade:duration={END_TRANS}:offset={acc - END_TRANS:.4f}[joined]")
            cur = "[joined]"

        # e. effects (under the text)
        fx = final_effects(plan, tl.montage, tl.beats)
        if fx:
            parts.append(f"{cur}{','.join(fx)}[fx]")
            cur = "[fx]"
        if "pulse_on_beat" in plan.effects and tl.beats:
            parts.append(pulse_graph(cur, "[pulse]", plan.size, tl.beats, tl.montage))
            cur = "[pulse]"
        if "glow" in plan.effects:
            parts.append(glow_graph(cur, "[glow]", tl.montage, plan.size))
            cur = "[glow]"

        bparts, cur = blend_effects(cur, plan, size, tl.montage, tl.total, fx_inputs)
        parts += bparts

        # camera moves at set times ("shake at 12 s"), under the text so the words stay steady
        mg = moves_graph(cur, "[moved]", plan.moves, plan.size, tl.montage, FPS)
        if mg:
            parts.append(mg)
            cur = "[moved]"
        if plan.loop and not plan.show_end_card and tl.total > 2:
            parts.append(loop_graph(cur, tl.total, "[looped]"))
            cur = "[looped]"

        # f. text layers
        H = size[1]
        for k, ((_, a, b, anim), li, (lx, ly)) in enumerate(zip(layers, layer_idx, layer_pos)):
            dur = b - a
            d = min(0.3, max(dur / 3, 0.05))
            chain = "format=rgba"
            if anim in ("fade", "slide"):
                chain += f",fade=in:st=0:d={d:.3f}:alpha=1,fade=out:st={dur - d:.3f}:d={d:.3f}:alpha=1"
            elif anim == "fadeout":
                chain += f",fade=out:st={dur - d:.3f}:d={d:.3f}:alpha=1"
            chain += f",setpts=PTS-STARTPTS+{a:.3f}/TB"
            parts.append(f"[{li}:v]{chain}[o{k}]")
            y = (f"'{ly}+if(lt(t,{a + 0.35:.3f}),{H * 0.06:.0f}*pow(1-(t-{a:.3f})/0.35,2),0)'"
                 if anim == "slide" else str(ly))
            parts.append(f"{cur}[o{k}]overlay=x={lx}:y={y}:eof_action=pass:enable='between(t,{a:.3f},{b:.3f})'[v{k}]")
            cur = f"[v{k}]"
        parts.append(f"{cur}format=yuv420p[vout]")

        # g. audio
        total = tl.total
        clip_labels = []
        for i, has in enumerate(seg_audio):
            if not has:
                continue
            s0, e0 = cut_start[i], cut_end[i]
            L = lens[i] - s0 - e0
            start = tl.starts[i] + s0
            fi = min(0.15, L / 4)
            if i in overlap_audio:   # J/L cut: longer sound, faded over the overlap
                k, pre, dur = overlap_audio[i]
                fin, fout = max(fi, pre), max(fi, dur - L - pre)
                parts.append(f"[{k}:a]atrim=0:{dur:.4f},asetpts=PTS-STARTPTS,"
                             f"afade=in:st=0:d={fin:.3f},afade=out:st={max(dur - fout, 0):.3f}:d={fout:.3f},"
                             f"adelay={int(max(start - pre, 0) * 1000)}:all=1[ca{i}]")
                clip_labels.append(f"[ca{i}]")
                continue
            parts.append(f"[{i}:a]atrim=start={s0:.4f}:end={lens[i] - e0:.4f},asetpts=PTS-STARTPTS,"
                         f"afade=in:st=0:d={fi:.3f},afade=out:st={max(L - fi, 0):.3f}:d={fi:.3f},"
                         f"adelay={int(start * 1000)}:all=1[ca{i}]")
            clip_labels.append(f"[ca{i}]")
        mv = plan.music_volume * (0.45 if (clip_labels or clip_audio_idx is not None) else 1.0)
        audio_in = []
        if music_idx is not None:
            parts.append(f"[{music_idx}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,volume={mv:.3f},"
                         f"aresample=44100,aformat=channel_layouts=stereo[mus]")
            audio_in.append("[mus]")
        for lab in clip_labels:
            parts.append(f"{lab}aresample=44100,aformat=channel_layouts=stereo{lab[:-1]}s]")
            audio_in.append(f"{lab[:-1]}s]")
        if clip_audio_idx is not None:
            # the clip's own sound, unbroken, so voice/music stay in sync with the picture
            parts.append(f"[{clip_audio_idx}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,"
                         f"aresample=44100,aformat=channel_layouts=stereo[clipa]")
            audio_in.append("[clipa]")
        if not audio_in:
            parts.append(f"anullsrc=r=44100:cl=stereo,atrim=0:{total:.3f}[aout0]")
        elif len(audio_in) == 1:
            parts.append(f"{audio_in[0]}apad,atrim=0:{total:.3f}[aout0]")
        else:
            parts.append(f"{''.join(audio_in)}amix=inputs={len(audio_in)}:duration=longest:normalize=0,"
                         f"apad,atrim=0:{total:.3f}[aout0]")
        parts.append(f"[aout0]afade=in:st=0:d=0.4,afade=out:st={max(total - 1.5, 0):.3f}:d=1.5[aout]")

        cmd += ["-filter_complex", ";".join(parts), "-map", "[vout]", "-map", "[aout]",
                "-t", f"{total:.3f}", "-r", str(FPS), *encode.final_args(),
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", encode.audio_bitrate(),
                "-movflags", "+faststart", str(out_path)]
        ts = time.time()
        _run(cmd)
        _log(f"final pass ({len(layers)} text layers): {time.time() - ts:.1f}s; total {time.time() - t0:.1f}s")
        return out_path
    finally:
        if not keep_temp:
            shutil.rmtree(tmp, ignore_errors=True)
