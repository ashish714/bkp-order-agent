from types import SimpleNamespace

import pytest

from reel_agent.chat import ReelChat


class Block(SimpleNamespace):
    def model_dump(self):
        return dict(self.__dict__)


class ScriptedClaude:
    """Fake Anthropic client: returns the scripted replies in order, records requests."""
    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        # snapshot the messages: the session keeps mutating its list
        self.requests.append({**kw, "messages": [dict(m) for m in kw["messages"]]})
        return SimpleNamespace(content=self.replies.pop(0))


def tool(id_, **inp):
    return Block(type="tool_use", id=id_, name="edit_video", input=inp)


def text(t):
    return Block(type="text", text=t)


def load(chat, media_dir, names=None):
    for p in sorted(media_dir.iterdir()):
        if names is None or p.name in names:
            chat.add_file(p.name, p.read_bytes())


def test_claude_chat_renders_then_revises(media_dir, tmp_path):
    fake = ScriptedClaude(
        [text("Here's a warm 8-second Reel."),
         tool("t1", format="reel", duration=8, look="warm", transition="fade", pace="medium",
              title="New drop", price="$24", cta="Shop now", brand_color="#6D4C41", text_color="#FFFFFF")],
        [text("Price updated and the clip is gone."),
         tool("t2", price="$19", exclude_files=["02_unbox.mp4"])],
    )
    chat = ReelChat(tmp_path / "s", client=fake)
    load(chat, media_dir)
    assert chat.mode == "claude"

    t1 = chat.send("8 sec warm reel, $24")
    assert t1.error is None and t1.video and (chat.out_dir / t1.video).exists()
    assert t1.reply == "Here's a warm 8-second Reel."
    assert "02_unbox.mp4" in [s["file"] for s in t1.shots]

    t2 = chat.send("make it $19 and drop the unboxing clip")
    assert t2.video != t1.video
    assert t2.plan["price"] == "$19" and t2.plan["look"] == "warm"   # unchanged fields kept
    assert "02_unbox.mp4" not in [s["file"] for s in t2.shots]

    # second request carries the tool result for the first call, then the new message
    first = fake.requests[1]["messages"][-1]["content"]
    assert first[0]["type"] == "tool_result" and first[0]["tool_use_id"] == "t1"
    assert "make it $19" in first[1]["text"] and "Current plan" in first[1]["text"]
    roles = [m["role"] for m in fake.requests[1]["messages"]]
    assert roles == ["user", "assistant", "user"]


def test_claude_can_just_reply(tmp_path):
    fake = ScriptedClaude([text("Add some photos or clips first, then tell me what you'd like.")])
    chat = ReelChat(tmp_path / "s", client=fake)
    t = chat.send("make me a reel")
    assert t.video is None and "Add some photos" in t.reply
    assert "none yet" in fake.requests[0]["messages"][0]["content"][-1]["text"]


def test_claude_error_keeps_session_usable(tmp_path):
    def boom(**kw):
        raise RuntimeError("401 invalid x-api-key")
    chat = ReelChat(tmp_path / "s", client=SimpleNamespace(messages=SimpleNamespace(create=boom)))
    t = chat.send("hi")
    assert "API key" in t.reply and chat.messages == []


def test_simple_chat_flow(media_dir, tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("REEL_AGENT_MODE", raising=False)
    chat = ReelChat(tmp_path / "s")
    assert chat.mode == "simple"
    load(chat, media_dir, {"01_front.jpg", "02_unbox.mp4", "03_detail.jpg"})

    t1 = chat.send("10 sec warm reel, $24")
    assert t1.video and t1.plan["duration"] == 10 and t1.plan["price"] == "$24"

    t2 = chat.send("shorter please, and remove 02_unbox")
    assert t2.plan["duration"] == pytest.approx(7.0)
    assert t2.plan["look"] == "warm"
    assert "02_unbox.mp4" not in [s["file"] for s in t2.shots]

    t3 = chat.send("hmm")
    assert t3.video is None and "couldn't tell" in t3.reply


def test_uploads_sorted_into_media_music_logo(tmp_path):
    chat = ReelChat(tmp_path / "s", mode="simple")
    assert chat.add_file("../../evil name.jpg", b"x") == "media"
    assert (chat.media_dir / "evil_name.jpg").exists()
    assert chat.add_file("song.mp3", b"x") == "music" and chat.music.name == "song.mp3"
    assert chat.add_file("Logo.png", b"x") == "logo" and chat.logo.name == "Logo.png"
    assert chat.files() == ["evil_name.jpg"]


def test_simple_chat_new_features_merge(media_dir, tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("REEL_AGENT_MODE", raising=False)
    chat = ReelChat(tmp_path / "s")
    load(chat, media_dir, {"01_front.jpg", "02_unbox.mp4", "03_detail.jpg"})
    t1 = chat.send("8 sec reel, vignette")
    assert t1.video and t1.plan["effects"] == ["vignette"] and len(t1.cuts) == 2
    t2 = chat.send("add grain, spin at 2 sec, reverse 02_unbox")
    assert t2.plan["effects"] == ["vignette", "grain"]
    assert t2.cuts[0]["transition"] == "spin"
    assert t2.plan["reverse_files"] == ["02_unbox.mp4"]
    t3 = chat.send("upbeat, on the beat")
    assert "music" in t3.reply.lower()   # beat sync without music explains itself
    assert "Cuts: #1 at" in chat._state()


class FlakyClaude(ScriptedClaude):
    """Rejects any request whose history has a tool call without its result (like the real API)."""
    def _create(self, **kw):
        msgs = kw["messages"]
        for i, m in enumerate(msgs):
            if m["role"] != "assistant":
                continue
            ids = {b["id"] for b in m["content"] if b.get("type") == "tool_use"}
            nxt = msgs[i + 1]["content"] if i + 1 < len(msgs) else []
            answered = {b.get("tool_use_id") for b in nxt if isinstance(b, dict)}
            if i + 1 < len(msgs) and ids - answered:
                raise RuntimeError("400 tool_use ids were found without tool_result blocks")
        if self.replies and self.replies[0] == "boom":
            self.replies.pop(0)
            raise RuntimeError("500 overloaded")
        return super()._create(**kw)


def test_claude_follow_ups_keep_working_after_errors(media_dir, tmp_path, monkeypatch):
    monkeypatch.setattr("reel_agent.chat.render", lambda *a, **k: None)
    fake = FlakyClaude(
        [tool("t1", duration=8, look="warm"), tool("t2", title="Hi")],   # two edits in one reply
        "boom",                                                          # one failed request...
        [text("Tilted the end."), tool("t3", moves=[{"move": "tilt_right", "at": 20}])],
        [text("Shook it."), tool("t4", moves=[{"move": "shake", "at": 3}])],
    )
    chat = ReelChat(tmp_path / "s", client=fake)
    load(chat, media_dir, {"01_front.jpg", "03_detail.jpg"})
    t1 = chat.send("8 sec warm reel")
    assert t1.error is None and chat.plan.look == "warm" and chat.plan.title == "Hi"
    t2 = chat.send("tilt for the last 10 seconds")      # first try fails, retried with fresh history
    assert t2.error is None and chat.plan.moves[0]["move"] == "tilt_right"
    t3 = chat.send("shake at 3s")
    assert t3.error is None and chat.plan.moves[0]["move"] == "shake"
    assert chat.plan.look == "warm"                     # earlier edits are kept
