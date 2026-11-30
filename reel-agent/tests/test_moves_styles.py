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
