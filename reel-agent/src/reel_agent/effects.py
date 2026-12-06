"""Filters (looks), adjustments and effects as ffmpeg filter strings."""
from __future__ import annotations

import re

from .plan import EditPlan

LOOK_FILTERS = {
    "natural": "eq=saturation=1.05",
    "warm": "colorbalance=rs=0.07:gs=0.02:bs=-0.08:rm=0.04:bm=-0.04,eq=saturation=1.1:contrast=1.03",
    "cool": "colorbalance=rs=-0.05:bs=0.07:bm=0.04,eq=saturation=0.95:contrast=1.04",
    "moody": "eq=contrast=1.15:brightness=-0.04:saturation=0.8,colorbalance=bs=0.05:bh=0.03",
    "vibrant": "eq=saturation=1.35:contrast=1.06",
    "bw": "hue=s=0,eq=contrast=1.12",
    "clean": "eq=contrast=1.04:brightness=0.02:saturation=1.05",
    "vintage": "curves=preset=vintage,eq=saturation=0.85",
    "film": "curves=m='0/0.06 0.5/0.5 1/0.94',colorbalance=rs=0.04:bs=-0.03:bh=0.04,eq=saturation=0.9:contrast=1.05",
    "cinematic": "colorbalance=rs=-0.06:bs=0.08:rh=0.08:bh=-0.08,eq=contrast=1.12:saturation=1.05",
    "golden": "colorbalance=rs=0.04:gs=0.03:bs=-0.10:rm=0.05:gm=0.03:bm=-0.09:rh=0.03:gh=0.03:bh=-0.06,eq=saturation=1.08:brightness=0.02",
    "pastel": "eq=saturation=0.75:brightness=0.05:contrast=0.9,colorbalance=rs=0.03:bs=0.04",
    "noir": "hue=s=0,eq=contrast=1.35:brightness=-0.03,curves=preset=strong_contrast",
    "faded": "curves=all='0/0.12 1/0.92',eq=saturation=0.8",
    "vivid": "vibrance=intensity=0.6,eq=contrast=1.08",
    # style grades
    "sunset": "colorbalance=rs=0.10:gs=-0.02:bs=0.07:rm=0.08:gm=-0.03:bm=-0.02:rh=0.07:gh=0.02:bh=-0.08,"
              "eq=saturation=1.3:contrast=1.1",
    "neon": "colorbalance=rs=0.08:bs=0.12:gm=-0.06:rh=-0.04:bh=0.06,eq=saturation=1.35:contrast=1.15:brightness=-0.03",
    "anime": "eq=saturation=1.45:contrast=1.08:brightness=0.03,"
             "lutrgb=r='floor(val/24)*24+12':g='floor(val/24)*24+12':b='floor(val/24)*24+12',unsharp=5:5:1.0",
    "comic": "eq=saturation=1.6:contrast=1.25,"
             "lutrgb=r='floor(val/48)*48+24':g='floor(val/48)*48+24':b='floor(val/48)*48+24',unsharp=7:7:1.6",
    "horror": "colorbalance=gs=0.04:bs=0.02:rh=0.02,eq=saturation=0.45:contrast=1.25:brightness=-0.06",
    # grading styles
    "teal_orange": "colorbalance=rs=-0.12:gs=0.02:bs=0.14:rh=0.12:gh=0.03:bh=-0.14,eq=saturation=1.15:contrast=1.08",
    "bleach_bypass": "eq=saturation=0.55:contrast=1.3,curves=all='0/0 0.25/0.18 0.75/0.85 1/1'",
    "high_contrast": "eq=contrast=1.35:saturation=1.1,curves=preset=increase_contrast",
    "orange_film": "colorbalance=rs=0.12:gs=0.04:bs=-0.12:rh=0.06:bh=-0.1,curves=m='0/0.04 0.5/0.52 1/0.96',"
                   "eq=saturation=1.05",
    "kodak": "colorbalance=rs=0.05:gs=0.01:bs=-0.04:rm=0.04:bm=-0.03:rh=0.04:gh=0.03:bh=-0.06,"
             "curves=all='0/0.03 0.25/0.22 0.75/0.8 1/0.97',eq=saturation=1.12:contrast=1.06",
    "fuji": "colorbalance=rs=-0.03:gs=0.03:bs=0.04:gm=0.03:rh=0.02:bh=-0.02,curves=all='0/0.05 0.5/0.5 1/0.95',"
            "eq=saturation=1.05:contrast=1.03",
    "cool_blue": "colorbalance=rs=-0.08:bs=0.12:rm=-0.04:bm=0.08,eq=saturation=0.9:contrast=1.05",
    "desaturated": "eq=saturation=0.5:contrast=1.05",
}


def look_and_adjust(plan: EditPlan) -> str:
    if getattr(plan, "defer_look", False):   # matching a reference: the grade is added later, after measuring
        return "null"
    parts = [LOOK_FILTERS[plan.look]]
    if any((plan.brightness, plan.contrast, plan.saturation)):
        parts.append(f"eq=brightness={plan.brightness * 0.25:.3f}:contrast={1 + plan.contrast * 0.5:.3f}"
                     f":saturation={1 + plan.saturation * 0.8:.3f}")
    if plan.warmth:
        # 6500K is neutral; warmer = lower temperature
        parts.append(f"colortemperature=temperature={6500 - plan.warmth * 2500:.0f}:mix=0.8")
    if "sharpen" in plan.effects:
        parts.append("unsharp=5:5:0.8")
    return ",".join(parts)


def final_effects(plan: EditPlan, montage_end: float, beats=None) -> list[str]:
    """Filters applied to the whole montage (not the end card), in order."""
    W, H = plan.size
    on = f"lt(t,{montage_end:.3f})"
    fx = []
    e = set(plan.effects)
    if "shake" in e:
        a = round(W / 1080 * 14)
        fx.append(f"scale={int(W * 1.06) // 2 * 2}:{int(H * 1.06) // 2 * 2},"
                  f"crop={W}:{H}:x='(iw-{W})/2+{on}*{a}*sin(t*21)':y='(ih-{H})/2+{on}*{a}*cos(t*17)'")
    if "flash_on_beat" in e and beats:
        ph = f"mod(t-{beats.first:.3f},{beats.period:.4f})"
        fx.append(f"eq=brightness='0.22*exp(-{ph}*16)*{on}':eval=frame")
    if "retro" in e:
        o = round(W / 1080 * 5)
        fx.append(f"rgbashift=rh={o}:bh=-{o}:enable='{on}',noise=alls=16:allf=t:enable='{on}',"
                  f"eq=saturation=0.85:enable='{on}'")
    if "grain" in e:
        fx.append(f"noise=alls=10:allf=t+u:enable='{on}'")
    if "vignette" in e:
        fx.append(f"vignette=PI/4.5:enable='{on}'")
    if "chromatic" in e:
        o = max(2, round(W / 1080 * 4))
        fx.append(f"rgbashift=rh=-{o}:bh={o}:enable='{on}'")
    if "fisheye" in e:
        fx.append(f"lenscorrection=k1=-0.38:k2=0.06:i=bilinear:enable='{on}'")
    elif "lens_distortion" in e:
        fx.append(f"lenscorrection=k1=-0.16:k2=0.02:i=bilinear:enable='{on}'")
    if "motion_blur" in e:
        fx.append("tmix=frames=3:weights='1 2 1'")
    if "letterbox" in e:
        bar = int(H * (0.11 if H > W else 0.08))
        fx.append(f"drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill:enable='{on}',"
                  f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill:enable='{on}'")
    return fx


def glow_graph(label_in: str, label_out: str, montage_end: float, size=(1080, 1920)) -> str:
    """Soft glow: blur a quarter-size copy (16x fewer pixels), scale it back, screen-blend."""
    W, H = size
    return (f"{label_in}split[gA][gB];[gB]scale={W // 4}:{H // 4},gblur=sigma=6,scale={W}:{H}[gC];"
            f"[gA][gC]blend=all_mode=screen:all_opacity=0.35:enable='lt(t,{montage_end:.3f})'{label_out}")


def pulse_graph(label_in: str, label_out: str, size, beats, montage_end: float) -> str:
    """Zoom punch on every beat: a 7% zoomed copy shown for the first 0.12 s after each beat."""
    W, H = size
    zw, zh = int(W * 1.07) // 2 * 2, int(H * 1.07) // 2 * 2
    on = (f"lt(mod(t-{beats.first:.3f}+0.02,{beats.period:.4f}),0.14)*gte(t,{beats.first - 0.02:.3f})"
          f"*lt(t,{montage_end:.3f})")
    return (f"{label_in}split[pA][pB];[pB]scale={zw}:{zh},crop={W}:{H}[pC];"
            f"[pA][pC]overlay=0:0:enable='{on}'{label_out}")


# ---------------------------------------------------------------- timed camera moves
def _ease_window(ramp: float, d: float) -> str:
    """0 -> 1 over `ramp` s, hold, back to 0 over the last `ramp` s (smoothstep), in local time t."""
    r = max(min(ramp, d / 2), 0.04)
    return f"(st(0,clip(min(t/{r:.3f},({d:.3f}-t)/{r:.3f}),0,1))*ld(0)*(3-2*ld(0)))"


def _ss(x: str) -> str:
    """Smoothstep of an expression already clipped to 0..1."""
    return f"(({x})*({x})*(3-2*({x})))"


def _zoom_rotate(W: int, H: int, zoom: str, angle: str, fps: int = 30, dx: str = "0", dy: str = "0") -> str:
    """Zoom (>=1) and rotate around the centre, always filling the frame (no black corners).

    Done with one `perspective` filter so the frame size never changes: newer ffmpeg builds
    refuse filters (like scale with eval=frame) that change the size from frame to frame."""
    T = f"(in/{fps})"
    zoom, angle, dx, dy = (re.sub(r"\bt\b", T, e) for e in (zoom, angle, dx, dy))  # local time -> frames
    r = max(W, H) / min(W, H)
    z = f"max({zoom},abs(cos({angle}))+{r:.4f}*abs(sin({angle})))" if angle != "0" else zoom
    cx, cy = W / 2, H / 2
    ox, oy = (f"{cx:.1f}+({dx})*{W}", f"{cy:.1f}+({dy})*{H}") if (dx, dy) != ("0", "0") else (f"{cx:.1f}", f"{cy:.1f}")
    pts = []
    for ux, uy in ((-cx, -cy), (cx, -cy), (-cx, cy), (cx, cy)):
        pts.append(f"{ox}+({ux:.1f}*cos({angle})-({uy:.1f})*sin({angle}))/({z})")
        pts.append(f"{oy}+({ux:.1f}*sin({angle})+({uy:.1f})*cos({angle}))/({z})")
    names = ("x0", "y0", "x1", "y1", "x2", "y2", "x3", "y3")
    return "perspective=" + ":".join(f"{n}='{e}'" for n, e in zip(names, pts)) + ":interpolation=linear:eval=frame"


def move_filter(move: dict, size: tuple[int, int]) -> str:
    """ffmpeg filter for one move, with t = seconds since the move started."""
    W, H = size
    d, s, kind = move["duration"], move["strength"], move["move"]
    if kind == "shake":
        a = W * 0.03 * s
        zw, zh = int(W * 1.08) // 2 * 2, int(H * 1.08) // 2 * 2
        decay = f"(1-0.6*t/{d:.3f})"
        return (f"scale={zw}:{zh},crop={W}:{H}:x='(iw-{W})/2+{a:.1f}*{decay}*sin(t*57)*cos(t*13)'"
                f":y='(ih-{H})/2+{a:.1f}*{decay}*cos(t*43)*sin(t*7+1)'")
    if kind in ("tilt_left", "tilt_right"):
        sign = -1 if kind == "tilt_left" else 1
        ang = f"({sign * 0.14 * s:.4f}*{_ease_window(0.3, d)})"
        return _zoom_rotate(W, H, "1", ang)
    if kind == "swing":
        ang = f"({0.10 * s:.4f}*sin(2*PI*t/0.9)*{_ease_window(0.25, d)})"
        return _zoom_rotate(W, H, "1", ang)
    if kind == "spin":
        p = f"clip(t/{d:.3f},0,1)"
        ang = f"(2*PI*{p}*{p}*(3-2*{p}))"
        return _zoom_rotate(W, H, "1", ang)
    if kind == "zoom_in":
        return _zoom_rotate(W, H, f"(1+{0.3 * s:.3f}*{_ease_window(0.35, d)})", "0")
    if kind == "zoom_out":
        p = f"clip(t/{d:.3f},0,1)"
        return _zoom_rotate(W, H, f"(1+{0.35 * s:.3f}*(1-{p}*{p}*(3-2*{p})))", "0")
    if kind == "punch":
        return _zoom_rotate(W, H, f"(1+{0.18 * s:.3f}*exp(-t*{6 / d:.3f}))", "0")
    if kind == "flash":
        return f"eq=brightness='{min(0.9, 0.7 * s):.3f}*exp(-t*{4 / d:.3f})':eval=frame"
    if kind == "blur":
        return f"gblur=sigma={14 * s:.1f}"
    if kind == "glitch":
        o = int(14 * s * W / 1080)
        return (f"rgbashift=rh={o}:bh=-{o}:gv={max(o // 3, 1)},noise=alls={int(22 * s)}:allf=t,"
                f"crop={W}:{H}:x='{o}*gt(sin(t*71),0.6)':y=0,scale={W}:{H}")
    if kind == "bw":
        return "hue=s=0,eq=contrast=1.12"

    p = f"clip(t/{d:.3f},0,1)"
    e = _ss(p)                                   # 0 -> 1 across the move, eased
    if kind in ("pan_left", "pan_right", "tilt_up", "tilt_down"):
        # zoom in a little so there is room to move, then glide across that room
        z = f"(1+{0.2 * s:.3f}*{_ease_window(0.4, d)})"
        room = f"((1-1/{z})/2*0.95)"
        sign = 1 if kind in ("pan_right", "tilt_down") else -1
        off = f"({sign}*{room}*(2*{e}-1))"
        if kind.startswith("pan"):
            return _zoom_rotate(W, H, z, "0", dx=off)
        return _zoom_rotate(W, H, z, "0", dy=off)
    if kind in ("crane_up", "crane_down"):
        # rise (or sink) while easing out of a zoom: like the camera lifting away
        z = f"(1+{s:.3f}*{_ease_window(0.4, d)}*(0.28-0.2*{e}))"
        room = f"((1-1/{z})/2*0.95)"
        sign = -1 if kind == "crane_up" else 1
        return _zoom_rotate(W, H, z, "0", dy=f"({sign}*{room}*(2*{e}-1))")
    if kind == "dolly_in":
        push = _ss(f"clip(t/{0.85 * d:.3f},0,1)")
        back = _ss(f"clip(({d:.3f}-t)/{0.15 * d:.3f},0,1)")
        return _zoom_rotate(W, H, f"(1+{0.3 * s:.3f}*{push}*{back})", "0")
    if kind == "dolly_out":
        start = _ss(f"clip(t/{0.15 * d:.3f},0,1)")
        pull = _ss(f"clip((t-{0.15 * d:.3f})/{0.85 * d:.3f},0,1)")
        return _zoom_rotate(W, H, f"(1+{0.3 * s:.3f}*{start}*(1-{pull}))", "0")
    if kind == "rotate_180":
        # turn upside down, hold, then carry on round to upright (no snap back)
        a1 = _ss(f"clip(t/{0.4 * d:.3f},0,1)")
        a2 = _ss(f"clip((t-{0.6 * d:.3f})/{0.4 * d:.3f},0,1)")
        return _zoom_rotate(W, H, "1", f"(PI*({a1}+{a2}))")
    if kind == "reveal":
        return (_zoom_rotate(W, H, f"(1+{0.35 * s:.3f}*(1-{e}))", "0")
                + f",fade=in:st=0:d={max(0.2, 0.6 * d):.3f}")
    if kind == "stutter":
        return f"fps={max(4, round(8 / s))}"
    if kind == "trail":
        n = max(3, min(12, round(6 * s)))
        return f"tmix=frames={n}:weights='{' '.join(str(i + 1) for i in range(n))}'"
    if kind in ("freeze", "vertigo"):
        return "null"                            # handled in moves_graph / per shot
    raise ValueError(kind)


def move_windows(moves: list[dict], montage_end: float, fps: int = 30) -> list[tuple[float, float, dict]]:
    """(start, end, move) on frame boundaries, inside the montage, without overlaps."""
    out, last = [], 0.0
    for m in sorted(moves, key=lambda m: m["at"]):
        a = max(round(m["at"] * fps) / fps, last)
        b = min(round((m["at"] + m["duration"]) * fps) / fps, montage_end - 1 / fps)
        if b - a >= 3 / fps:
            out.append((a, b, {**m, "duration": round(b - a, 4)}))
            last = b
    return out


def moves_graph(label_in: str, label_out: str, moves: list[dict], size, montage_end: float,
                fps: int = 30) -> str | None:
    """Cut the video into pieces around each move, apply the move to its piece, join them back."""
    wins = move_windows(moves, montage_end, fps)
    if not wins:
        return None
    pieces, pos = [], 0.0
    for a, b, m in wins:
        if a > pos + 0.5 / fps:
            pieces.append((pos, a, None))
        pieces.append((a, b, m))
        pos = b
    pieces.append((pos, None, None))
    n = len(pieces)
    parts = [f"{label_in}split={n}" + "".join(f"[mv{i}]" for i in range(n))]
    for i, (a, b, m) in enumerate(pieces):
        if m and m["move"] == "freeze":
            # hold the first frame of the window for the whole window (the timing stays the same)
            chain = (f"[mv{i}]trim=start={a:.4f}:end={a + 1.5 / fps:.4f},setpts=PTS-STARTPTS,"
                     f"trim=end_frame=1,tpad=stop_mode=clone:stop_duration={b - a:.4f},trim=end={b - a:.4f}")
            parts.append(f"{chain},setsar=1,fps={fps},settb=1/{fps}[mp{i}]")
            continue
        trim = f"trim=start={a:.4f}" + (f":end={b:.4f}" if b is not None else "")
        chain = f"[mv{i}]{trim},setpts=PTS-STARTPTS"
        if m:
            chain += "," + move_filter(m, size)
        parts.append(f"{chain},setsar=1,fps={fps},settb=1/{fps}[mp{i}]")
    parts.append("".join(f"[mp{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,settb=1/{fps}{label_out}")
    return ";".join(parts)


# ---------------------------------------------------------------- blend / overlay effects
def _gbrp_blend(a: str, b: str, mode: str, opacity: float, on: str, out: str, tag: str) -> list[str]:
    """Blend two streams in RGB (blending in YUV shifts colours)."""
    return [f"{a}format=gbrp[{tag}A]", f"{b}format=gbrp[{tag}B]",
            f"[{tag}A][{tag}B]blend=all_mode={mode}:all_opacity={opacity:.2f}:enable='{on}',format=yuv420p{out}"]


def blend_effects(cur: str, plan, size, montage: float, total: float, inputs: dict) -> tuple[list[str], str]:
    """Bloom, tilt-shift / cinematic blur, double exposure, ghosting, then light overlays.
    inputs maps 'mask:<kind>' / 'overlay:<kind>' to ffmpeg input numbers."""
    W, H = size
    on = f"lt(t,{montage:.3f})"
    e = set(plan.effects)
    parts: list[str] = []
    n = 0

    def nxt():
        nonlocal n
        n += 1
        return f"[bx{n}]"

    if "bloom" in e:
        out = nxt()
        parts.append(f"{cur}split[blA][blB]")
        parts.append(f"[blB]scale={W // 4}:{H // 4},curves=all='0/0 0.6/0 1/1',gblur=sigma=8,scale={W}:{H}[blC]")
        parts += _gbrp_blend("[blA]", "[blC]", "screen", 0.85, on, out, "bl")
        cur = out
    for kind in ("tilt_shift", "cinematic_blur"):
        if kind in e and f"mask:{kind}" in inputs:
            out = nxt()
            k = inputs[f"mask:{kind}"]
            sat = ",eq=saturation=1.3:contrast=1.08" if kind == "tilt_shift" else ""
            parts.append(f"{cur}split[tsA{n}][tsB{n}]")
            parts.append(f"[tsB{n}]scale={W // 4}:{H // 4},gblur=sigma=5,scale={W}:{H},format=yuva420p[tsC{n}]")
            parts.append(f"[{k}:v]format=gray,scale={W}:{H},trim=duration={total:.3f}[tsM{n}]")
            parts.append(f"[tsC{n}][tsM{n}]alphamerge[tsD{n}]")
            parts.append(f"[tsA{n}][tsD{n}]overlay=0:0:eof_action=pass:enable='{on}'{sat}{out}")
            cur = out
    if "double_exposure" in e:
        out = nxt()
        lag = min(2.5, montage / 3)
        parts.append(f"{cur}split[deA][deB]")
        parts.append(f"[deB]tpad=start_duration={lag:.3f}:start_mode=clone,trim=duration={total:.3f}[deC]")
        parts += _gbrp_blend("[deA]", "[deC]", "screen", 0.45, on, out, "de")
        cur = out
    if "ghosting" in e:
        out = nxt()
        parts.append(f"{cur}split[ghA][ghB]")
        parts.append("[ghB]format=gbrp,lagfun=decay=0.93,format=yuv420p[ghC]")
        parts += _gbrp_blend("[ghA]", "[ghC]", "lighten", 0.7, on, out, "gh")
        cur = out
    from .fxlayers import OPACITY
    for kind in ("light_leak", "film_burn", "lens_flare", "particles", "bokeh", "smoke"):
        if kind in e and f"overlay:{kind}" in inputs:
            out = nxt()
            k = inputs[f"overlay:{kind}"]
            parts.append(f"[{k}:v]scale={W}:{H},fps=30,setsar=1,trim=duration={total:.3f},setpts=PTS-STARTPTS[ov{n}]")
            parts += _gbrp_blend(cur, f"[ov{n}]", "screen", OPACITY[kind], on, out, f"o{n}")
            cur = out
    return parts, cur


def loop_graph(cur: str, total: float, out: str, T: float = 0.6) -> str:
    """Seamless loop: the first T seconds fade in over the last T seconds."""
    return (f"{cur}split[lpA][lpB];[lpB]trim=0:{T:.3f},setpts=PTS-STARTPTS+{total - T:.3f}/TB,format=yuva420p,"
            f"fade=in:st={total - T:.3f}:d={T:.3f}:alpha=1[lpC];[lpA][lpC]overlay=eof_action=pass,format=yuv420p{out}")
