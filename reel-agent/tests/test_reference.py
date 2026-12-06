"""Matching a reference video: cuts, colour, length, mood, music."""
import subprocess
from pathlib import Path

import pytest

from conftest import make_clip, make_photo
from reel_agent import reference as R
from reel_agent.chat import ReelChat
from reel_agent.plan import EditPlan
from reel_agent.planner import simple_fields


def make_reference(path: Path) -> Path:
    """Cuts at 1.2, 3.7 and 4.5 s; warm, contrasty, grainy, letterboxed; with sound."""
    graph = ("[1:v]trim=0:2.5,setpts=PTS-STARTPTS[m];[3:v]trim=0:2.5,setpts=PTS-STARTPTS,format=yuv420p[l];"
             "[0:v][m][2:v][l]concat=n=4:v=1,format=yuv420p,colorbalance=rs=0.25:gs=0.05:bs=-0.25,"
             "eq=contrast=1.3,noise=alls=30:allf=t,drawbox=y=0:h=75:color=black:t=fill,"
             "drawbox=y=ih-75:h=75:color=black:t=fill[v]")
    subprocess.run(["ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:d=1.2",
                    "-f", "lavfi", "-i", "mandelbrot=size=360x640:rate=30",
                    "-f", "lavfi", "-i", "smptebars=size=360x640:rate=30:d=0.8",
                    "-f", "lavfi", "-i", "life=size=360x640:rate=30:mold=10:ratio=0.5:death_color=#203040:life_color=#e0a060",
                    "-f", "lavfi", "-i", "sine=f=440:d=7",
                    "-filter_complex", graph, "-map", "[v]", "-map", "4:a", "-shortest", str(path)], check=True)
    return path


@pytest.fixture(scope="module")
def ref_video(tmp_path_factory):
    return make_reference(tmp_path_factory.mktemp("ref") / "reference.mp4")


def test_reference_names():
    assert R.is_reference_name("reference.mp4") and R.is_reference_name("ref_2.MOV")
    assert R.is_reference_name("Ref.mov") and R.is_reference_name("reference-video.mp4")
    assert not R.is_reference_name("refresh.mp4") and not R.is_reference_name("02_ref.mp4")


def test_analyze_finds_cuts_colour_and_mood(ref_video):
    ref = R.analyze(ref_video)
    assert ref.cuts == pytest.approx([1.2, 3.7, 4.5], abs=0.05)
    assert ref.duration == pytest.approx(7.0, abs=0.1)
    assert ref.letterbox and ref.grain and not ref.bw and ref.has_audio
    assert "warm" in ref.summary()
    assert R.analyze(ref_video) is ref                           # cached
    assert (ref_video.parent / ".reference.mp4.ref.json").exists()


def test_plain_clip_has_no_mood(tmp_path):
    ref = R.analyze(make_clip(tmp_path / "plain.mp4", 4, "mandelbrot"))
    assert ref.cuts == [] and not (ref.letterbox or ref.grain or ref.bw or ref.vignette)


def test_rhythm_stretches_and_thins():
    ref = R.RefStyle("r", 10.0, [1.0, 2.0, 2.5, 6.0], {})
    assert R.rhythm(ref, 20) == [2.0, 2.0, 1.0, 7.0, 8.0]
    assert sum(R.rhythm(ref, 20, count=3)) == pytest.approx(20)
    assert len(R.rhythm(ref, 20, count=3)) == 3
    assert R.rhythm(ref, 20, count=1) == [20.0]


def test_colour_filter_moves_stats(tmp_path):
    clip = make_clip(tmp_path / "c.mp4", 2)
    src = R.analyze(clip).stats
    target = {"y": {"mean": 90, "std": 40}, "u": {"mean": 120, "std": 30}, "v": {"mean": 136, "std": 30}}
    out = tmp_path / "graded.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-vf", R.color_filter(src, target, 1.0),
                    str(out)], check=True)
    got = R.analyze(out).stats
    for p in "yuv":
        assert abs(got[p]["mean"] - target[p]["mean"]) < 4
        assert abs(got[p]["std"] - target[p]["std"]) < 6


def test_plan_match_values():
    assert EditPlan.from_dict({"match": ["colour", "rhythm", "song", "sparkles"]}).match == ["color", "cuts", "music"]
    assert EditPlan.from_dict({"match": "everything"}).match == ["color", "cuts", "length", "mood"]
    assert EditPlan().match == []


@pytest.mark.parametrize("text,match", [
    ("match the reference", ["color", "cuts", "length", "mood"]),
    ("make it like the reference video with its music", ["color", "cuts", "length", "mood", "music"]),
    ("match the colors of the reference", ["color"]),
    ("copy the cuts and colour from the reference", ["color", "cuts"]),
    ("don't match the reference", []),
    ("warm 30 sec reel", None),
])
def test_simple_mode_reads_match(text, match):
    assert simple_fields(text).get("match") == match


def test_adjust_plan_keeps_user_choices(ref_video):
    ref = R.analyze(ref_video)
    plan = EditPlan.from_dict({"match": ["color", "cuts", "length", "mood"], "duration": 30, "look": "warm"})
    auto = R.adjust_plan(plan, ref)
    assert auto.duration == pytest.approx(7.0, abs=0.1) and auto.transition == "cut"
    assert {"letterbox", "grain"} <= set(auto.effects) and auto.look == "natural"
    mine = R.adjust_plan(plan, ref, {"duration", "look"})
    assert mine.duration == 30 and mine.look == "warm"


def test_chat_matches_reference(tmp_path, ref_video):
    chat = ReelChat(tmp_path / "s", mode="simple")
    for i, src in enumerate(["testsrc2", "mandelbrot", "smptehdbars"]):
        p = make_clip(tmp_path / f"c{i}.mp4", 6, src)
        assert chat.add_file(p.name, p.read_bytes()) == "media"
    photo = make_photo(tmp_path / "p.jpg", 90)
    chat.add_file(photo.name, photo.read_bytes())
    assert chat.add_file("reference.mp4", ref_video.read_bytes()) == "reference"
    assert "reference.mp4" not in chat.files()

    turn = chat.send("match the reference")
    assert turn.error is None and "Matched the reference" in turn.reply
    assert [c["at"] for c in turn.cuts] == pytest.approx([1.2, 3.7, 4.5], abs=0.05)
    assert {c["transition"] for c in turn.cuts} == {"cut"}
    assert turn.length == pytest.approx(7.0, abs=0.1)
    assert "reference.mp4" not in {s["file"] for s in turn.shots}
    assert "Reference video: reference.mp4 (" in chat._state()

    turn = chat.send("don't match the reference, 10 sec")
    assert turn.error is None and "Matched" not in turn.reply and turn.length == pytest.approx(10, abs=0.6)


def test_named_file_as_reference_and_its_music(tmp_path, ref_video):
    chat = ReelChat(tmp_path / "s", mode="simple")
    for i in range(2):
        p = make_clip(tmp_path / f"c{i}.mp4", 6)
        chat.add_file(p.name, p.read_bytes())
    chat.add_file("44v.mp4", ref_video.read_bytes())
    turn = chat.send("use 44v as the reference, with its music")
    assert turn.error is None
    assert chat.plan.reference == "44v.mp4" and "music" in chat.plan.match
    assert "44v.mp4" not in {s["file"] for s in turn.shots}
    out = chat.out_dir / turn.video
    streams = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0",
                              str(out)], capture_output=True, text=True).stdout
    assert "audio" in streams


def test_match_without_reference_explains(tmp_path):
    chat = ReelChat(tmp_path / "s", mode="simple")
    p = make_clip(tmp_path / "c.mp4", 4)
    chat.add_file(p.name, p.read_bytes())
    turn = chat.send("match the reference")
    assert turn.error is None and "upload it named reference.mp4" in turn.reply
