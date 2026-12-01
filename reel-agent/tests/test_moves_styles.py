"""Timed camera moves ("shake at 12 s", "tilt at 5 s") and style backgrounds ("GTA 6 style")."""
import subprocess

import numpy as np
import pytest
from PIL import Image

from reel_agent import backgrounds
from reel_agent.chat import ReelChat
from reel_agent.effects import move_filter, move_windows
from reel_agent.media import find_media
from reel_agent.plan import MOVES, STYLES, EditPlan
from reel_agent.planner import simple_fields, with_style_defaults
from reel_agent.render import prepare_timeline, render


def frame_at(path, t, size=(1080, 1920)):
    W, H = size
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return np.frombuffer(raw[:W * H * 3], np.uint8).reshape(H, W, 3).astype(np.int16)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout
    return float(out)


# ---------------------------------------------------------------- parsing
@pytest.mark.parametrize("text,expected", [
    ("shake the video at 12 seconds", [("shake", 12.0, 0.8)]),
    ("tilt it at 5s", [("tilt_right", 5.0, 1.2)]),
    ("shake at 1.5 seconds. warm look", [("shake", 1.5, 0.8)]),
    ("tilt left at 0:04", [("tilt_left", 4.0, 1.2)]),
    ("zoom in at 8 sec for 2 seconds", [("zoom_in", 8.0, 2.0)]),
    ("tilt at 3s and shake at 9s", [("tilt_right", 3.0, 1.2), ("shake", 9.0, 0.8)]),
    ("spin the video at 6s, flash at 10s", [("spin", 6.0, 0.8), ("flash", 10.0, 0.35)]),
    ("black and white at 6s for 2 sec", [("bw", 6.0, 2.0)]),
])
def test_simple_mode_reads_timed_moves(text, expected):
    got = [(m["move"], m["at"], m["duration"]) for m in simple_fields(text)["moves"]]
    assert got == expected


def test_moves_dont_change_length_or_transitions():
    f = simple_fields("15 sec reel, shake at 12s for 2 seconds, spin transition at 5 s")
    assert f["duration"] == 15.0
    assert f["cut_transitions"] == [{"at": 5.0, "transition": "spin"}]
    assert [m["move"] for m in f["moves"]] == ["shake"]
    assert simple_fields("glitch at 8 s")["cut_transitions"] == [{"at": 8.0, "transition": "glitch"}]


def test_style_words():
    f = simple_fields("make it gta 6 style, $20")
    assert f["style"] == "sunset_city" and f["look"] == "sunset" and f["price"] == "$20"
    assert simple_fields("cyberpunk vibe, moody")["look"] == "moody"      # the user's own look wins
    assert "style" not in simple_fields("horror movie night")            # weak words need "style"...
    assert simple_fields("horror style")["style"] == "horror"
    assert simple_fields("anime style, keep the original background")["background"] == "keep"
    assert simple_fields("no style")["style"] == ""


def test_plan_normalises_moves_and_style():
    p = EditPlan(moves=[{"move": "tilt", "at": 5}, {"move": "nope", "at": 1}, {"move": "shake"},
                        {"move": "zoom", "at": "2", "duration": 99, "strength": 0}], style="GTA 6")
    assert p.moves == [{"move": "zoom_in", "at": 2.0, "duration": 10.0, "strength": 0.2},
                       {"move": "tilt_right", "at": 5.0, "duration": 1.2, "strength": 1.0}]
    assert p.style == "sunset_city" and p.background_mode == "replace"
    assert EditPlan(style="anime", background="keep").background_mode == "keep"
    assert EditPlan().background_mode == "keep"
    d = with_style_defaults({"style": "cyberpunk"}, {"effects": ["grain"]})
    assert d["look"] == "neon" and d["effects"] == ["grain", "glow"]


def test_move_windows_clip_and_dont_overlap():
    wins = move_windows([{"move": "shake", "at": 1.0, "duration": 2.0, "strength": 1},
                         {"move": "flash", "at": 2.0, "duration": 0.5, "strength": 1},
                         {"move": "tilt_left", "at": 9.5, "duration": 2.0, "strength": 1}], montage_end=10)
    assert [(round(a, 2), round(b, 2)) for a, b, _ in wins] == [(1.0, 3.0), (9.5, 9.97)]


def test_every_move_has_a_filter():
    for kind in MOVES:
        assert move_filter({"move": kind, "duration": 1.0, "strength": 1.0}, (1080, 1920))


# ---------------------------------------------------------------- rendering
def test_render_with_moves(media_dir, tmp_path):
    plan = EditPlan(duration=8, end_card=False, drop_blurry=False,
                    moves=[{"move": m, "at": t} for m, t in (("shake", 1.0), ("tilt_left", 2.5), ("zoom_in", 4.2),
                                                             ("spin", 5.6), ("flash", 6.6), ("glitch", 7.1))])
    plain = EditPlan.from_dict({**plan.to_dict(), "moves": []})
    tl = prepare_timeline(find_media(media_dir), plan)
    out = render(tl, plan, tmp_path / "moves.mp4")
    ref = render(prepare_timeline(find_media(media_dir), plain), plain, tmp_path / "plain.mp4")
    assert abs(duration(out) - duration(ref)) < 0.1
    # before any move the frames match; in the middle of a tilt and a zoom they don't
    assert np.abs(frame_at(out, 0.5) - frame_at(ref, 0.5)).mean() < 3
    for t in (3.1, 4.8):
        assert np.abs(frame_at(out, t) - frame_at(ref, t)).mean() > 8, t


class FakeSegmenter:
    """The subject is an ellipse in the middle of the frame."""
    def mask(self, frame):
        H, W = frame.shape[:2]
        y, x = np.ogrid[:H, :W]
        return (((x - W / 2) / (W * 0.25)) ** 2 + ((y - H / 2) / (H * 0.25)) ** 2 < 1).astype(np.float32)


def test_every_style_draws_a_scene():
    assert set(backgrounds.SCENES) == set(STYLES)
    for style in STYLES:
        im = backgrounds.backdrop(style, (108, 192))
        assert im.size == (int(108 * backgrounds.DRIFT) // 2 * 2, int(192 * backgrounds.DRIFT) // 2 * 2)
        assert np.asarray(im).std() > 10, style


@pytest.mark.parametrize("seg", [True, False])
def test_style_background(media_dir, tmp_path, monkeypatch, seg):
    monkeypatch.setattr(backgrounds.Segmenter, "get", classmethod(lambda cls: FakeSegmenter() if seg else None))
    plan = EditPlan(duration=6, end_card=False, drop_blurry=False, style="gta")
    assets = [a for a in find_media(media_dir) if a.name in ("01_front.jpg", "02_unbox.mp4")]
    tl = prepare_timeline(assets, plan)
    out = render(tl, plan, tmp_path / "styled.mp4")
    assert render.background_modes == (["replace"] * 2 if seg else ["frame"] * 2)
    f = frame_at(out, 0.3)
    top = f[30:150, 400:680].reshape(-1, 3).mean(0)     # sky of the sunset city: purple, not the photo
    assert top[2] > top[1] + 20 and top[0] > top[1], top
    if seg:  # the subject in the middle is still the footage
        centre = f[900:1000, 500:580].reshape(-1, 3).mean(0)
        assert abs(centre - f[30:150, 400:680].reshape(-1, 3).mean(0)).sum() > 40


def test_chat_simple_mode_adds_and_removes_moves(media_dir, tmp_path, monkeypatch):
    chat = ReelChat(tmp_path / "s", mode="simple")
    for a in find_media(media_dir)[:2]:
        chat.add_file(a.name, a.path.read_bytes())
    monkeypatch.setattr("reel_agent.chat.render", lambda *a, **k: None)
    chat.send("8 sec reel, no end card")
    chat.send("shake the video at 3 seconds")
    chat.send("tilt at 5s")
    assert [m["move"] for m in chat.plan.moves] == ["shake", "tilt_right"]
    chat.send("remove the shake")
    assert [m["move"] for m in chat.plan.moves] == ["tilt_right"]
    chat.send("gta 6 style")
    assert chat.plan.style == "sunset_city" and chat.plan.moves and chat.plan.look == "sunset"


# ---------------------------------------------------------------- quality / 4K
def test_quality_and_4k_options():
    assert simple_fields("30 sec reel in 4k")["resolution"] == "4k"
    assert simple_fields("high quality please")["quality"] == "high"
    p = EditPlan(resolution="4K")
    assert p.size == (2160, 3840) and p.quality == "high"
    assert EditPlan(format="youtube", resolution="uhd").size == (3840, 2160)
    assert EditPlan().size == (1080, 1920) and EditPlan().quality == "standard"


def test_render_4k(media_dir, tmp_path):
    plan = EditPlan(duration=5, resolution="4k", end_card=False, drop_blurry=False, title="Hello",
                    moves=[{"move": "tilt_left", "at": 1.0}])
    assets = [a for a in find_media(media_dir) if a.name in ("01_front.jpg", "02_unbox.mp4")]
    out = render(prepare_timeline(assets, plan), plan, tmp_path / "uhd.mp4")
    info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                           "stream=width,height,profile", "-of", "csv=p=0", str(out)],
                          capture_output=True, text=True).stdout.strip()
    assert info.startswith("2160,3840") or info.endswith("2160,3840"), info


# ---------------------------------------------------------------- round 1: camera moves + speed
@pytest.mark.parametrize("text,move", [
    ("pan left at 3s", "pan_left"), ("truck right at 2s", "pan_right"), ("tilt up at 5s", "tilt_up"),
    ("pedestal down at 5s", "tilt_down"), ("crane up at 4s", "crane_up"), ("dolly zoom at 6s", "vertigo"),
    ("crash zoom at 2s", "punch"), ("freeze frame at 10s", "freeze"), ("push in at 3s", "dolly_in"),
    ("pull out at 5s", "dolly_out"), ("reveal at 0s", "reveal"), ("stutter at 7s", "stutter"),
    ("motion trail at 9s", "trail"), ("rotate 180 at 3s", "rotate_180"), ("tilt at 5s", "tilt_right"),
])
def test_new_move_words(text, move):
    assert simple_fields(text)["moves"][0]["move"] == move


def test_speed_words():
    assert simple_fields("speed ramp")["speed_ramp"] == "fast_slow_fast"
    f = simple_fields("ramp to slow motion")
    assert f["speed_ramp"] == "fast_slow" and "speed" not in f
    assert simple_fields("timelapse")["speed"] == 6.0 and simple_fields("hyperlapse")["speed"] == 8.0
    f = simple_fields("super slow motion")
    assert f["speed"] == 0.25 and f["interpolate"] is True


def test_ramp_timing_maps_source_to_output():
    from reel_agent.render import ramp_timing
    expr, used = ramp_timing("fast_slow_fast", 3.0, 1.0)
    assert 2.0 < used < 6.0 and expr.count("if(") == 15


def test_render_new_moves(media_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(backgrounds.Segmenter, "get", classmethod(lambda cls: FakeSegmenter()))
    seq = [("pan_left", 0.3), ("tilt_up", 1.5), ("crane_up", 2.7), ("dolly_in", 3.9), ("dolly_out", 5.1),
           ("rotate_180", 6.3), ("reveal", 7.5), ("freeze", 8.3), ("stutter", 9.0), ("trail", 9.7),
           ("vertigo", 10.4)]
    plan = EditPlan(duration=12, end_card=False, drop_blurry=False, transition="cut",
                    moves=[{"move": m, "at": t, "duration": 1.0} for m, t in seq])
    plain = EditPlan.from_dict({**plan.to_dict(), "moves": []})
    assets = [a for a in find_media(media_dir) if a.name in ("02_unbox.mp4", "05_lifestyle.mp4", "01_front.jpg")]
    out = render(prepare_timeline(assets, plan), plan, tmp_path / "m.mp4")
    ref = render(prepare_timeline(assets, plain), plain, tmp_path / "r.mp4")
    assert abs(duration(out) - duration(ref)) < 0.1
    for name, t in (("pan_left", 0.3), ("rotate_180", 6.3), ("vertigo", 10.4)):
        assert np.abs(frame_at(out, t + 0.5) - frame_at(ref, t + 0.5)).mean() > 5, name
    # freeze: the frame stays the same through the window
    assert np.abs(frame_at(out, 8.6) - frame_at(out, 9.2)).mean() < 2   # reveal runs until 8.5


def test_render_speed_ramp_and_smooth_slowmo(media_dir, tmp_path):
    clip = [a for a in find_media(media_dir) if a.name == "02_unbox.mp4"]
    for plan in (EditPlan(duration=5, end_card=False, continuous=False, speed_ramp="fast_slow_fast"),
                 EditPlan(duration=3, end_card=False, continuous=False, speed=0.5, interpolate=True),
                 EditPlan(duration=5, end_card=False, continuous=False, speed=6)):
        out = render(prepare_timeline(clip, plan), plan, tmp_path / f"s{plan.speed}.mp4")
        # a 4 s clip at 6x (timelapse) only lasts ~0.7 s
        assert duration(out) > (0.5 if plan.speed > 1 else 2)


@pytest.mark.parametrize("kind", [k for k in MOVES if k not in ("freeze", "vertigo")])
def test_each_move_changes_the_picture(kind, tmp_path):
    """Run each move's filter on detailed footage: the middle of the move must differ from the source."""
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30", "-t", "1",
                    "-pix_fmt", "yuv420p", str(src)], check=True)
    f = move_filter({"move": kind, "duration": 1.0, "strength": 1.0}, (540, 960))
    out = tmp_path / "out.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf", f + ",format=yuv420p", str(out)], check=True)
    a, b = frame_at(src, 0.45, (540, 960)), frame_at(out, 0.45, (540, 960))
    # trails only change the moving parts of the picture
    assert a.shape == b.shape and np.abs(a - b).mean() > (1.5 if kind == "trail" else 4), kind


# ---------------------------------------------------------------- round 2: effects, transitions, looks
from reel_agent.plan import EFFECTS, LOOKS  # noqa: E402
from reel_agent.effects import LOOK_FILTERS  # noqa: E402
from reel_agent.fxlayers import OVERLAYS, _frames  # noqa: E402


def test_round2_words():
    assert simple_fields("light leak transition")["transition"] == "light_leak"
    assert "speed_ramp" not in simple_fields("speed ramp transition")
    assert simple_fields("light leaks, lens flare")["effects"] == ["light_leak", "lens_flare"]
    assert simple_fields("kodak film look")["look"] == "kodak"
    assert simple_fields("teal and orange")["look"] == "teal_orange"
    assert simple_fields("smash cut")["transition"] == "smash_cut"
    assert simple_fields("seamless loop")["loop"] is True
    assert simple_fields("l cut")["audio_overlap"] == "l"


def test_every_look_has_a_filter():
    assert set(LOOKS) <= set(LOOK_FILTERS)


def test_overlays_draw_light_on_black():
    for kind in OVERLAYS:
        fr = _frames(kind, 54, 96, 4)
        a = np.asarray(fr[1], np.float32)
        assert a.max() > 60 and a.mean() < 200, kind


def test_render_all_new_effects(media_dir, tmp_path):
    new = ["light_leak", "film_burn", "lens_flare", "particles", "bokeh", "smoke", "chromatic", "bloom",
           "fisheye", "tilt_shift", "cinematic_blur", "double_exposure", "ghosting", "motion_blur"]
    assert set(new) <= set(EFFECTS)
    assets = [a for a in find_media(media_dir) if a.name in ("01_front.jpg", "02_unbox.mp4", "03_detail.jpg")]
    base = EditPlan(duration=6, end_card=False, drop_blurry=False, look="kodak")
    ref = render(prepare_timeline(assets, base), base, tmp_path / "ref.mp4")
    plan = EditPlan.from_dict({**base.to_dict(), "effects": new, "loop": True,
                               "cut_transitions": [{"cut": 1, "transition": "light_leak"},
                                                   {"cut": 2, "transition": "smash_cut"}]})
    out = render(prepare_timeline(assets, plan), plan, tmp_path / "fx.mp4")
    assert abs(duration(out) - duration(ref)) < 0.15
    assert np.abs(frame_at(out, 2.0) - frame_at(ref, 2.0)).mean() > 10
    # seamless loop: the last frame is close to the first
    end = frame_at(out, duration(out) - 0.05)
    assert np.abs(end - frame_at(out, 0.0)).mean() < np.abs(end - frame_at(ref, duration(ref) - 0.05)).mean() + 5


def test_render_j_cut(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    for k, f in enumerate((300, 600)):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30",
                        "-f", "lavfi", "-i", f"sine=frequency={f}:sample_rate=44100", "-t", "4",
                        "-pix_fmt", "yuv420p", "-shortest", str(d / f"0{k}.mp4")], check=True)
    for mode in ("j", "l"):
        plan = EditPlan(duration=6, end_card=False, continuous=False, keep_audio=True, audio_overlap=mode,
                        transition="cut")
        out = render(prepare_timeline(find_media(d), plan), plan, tmp_path / f"{mode}.mp4")
        assert duration(out) > 4
