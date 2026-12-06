"""A chat session around the Reel agent.

The user uploads photos/clips, then chats: "15 sec warm reel for our candle,
$24" -> video. "Make it shorter" / "price is $19 now" / "drop the shaky clip"
-> new video. Each turn is one Claude call: Claude either replies in words
(e.g. asks a question) or calls the edit_video tool, which updates the plan
and re-renders.

Without an API key the session falls back to simple mode: keywords in each
message are merged into the current plan.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .media import VIDEO_EXT, find_media, pick_shots
from .plan import EditPlan
from .planner import MODEL, PLAN_SCHEMA, simple_fields, with_style_defaults
from .plan import MOVES
from .reference import adjust_plan, analyze, is_reference_name
from .render import Timeline, prepare_timeline, render

AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aac", ".ogg"}

EDIT_TOOL = {
    "name": "edit_video",
    "description": (
        "Create or update the video. Pass only the plan fields that should change; "
        "everything else keeps its current value. The video is re-rendered after the call."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            **{k: v for k, v in PLAN_SCHEMA["properties"].items()},
            "exclude_files": {"type": "array", "items": {"type": "string"},
                              "description": "File names to leave out of the video."},
            "include_files": {"type": "array", "items": {"type": "string"},
                              "description": "File names to bring back in (undo an exclude)."},
            "order": {"type": "array", "items": {"type": "string"},
                      "description": "File names in the order they should appear. Omit to keep the current order."},
        },
    },
}

SYSTEM = """You are Reel Agent, a friendly video editor for small shop owners, like CapCut \
but driven by chat. They upload product photos and clips and say what they want; you edit \
by calling edit_video, which re-renders the video.

What you can do (all through edit_video):
- Formats 9:16 / 1:1 / 4:5 / 16:9; length; pace; speed (whole video or per clip); reverse or \
mirror clips; drop, restore or reorder files.
- 45+ transitions: fade, dissolve, flash, fade_black, slide/push/wipe/cover/reveal in any \
direction, zoom, circle, radial, pixelize, blur, squeeze, slice, wind, doors, and drawn ones: \
spin, spin_left, flip, flip_up, cube_left/right, zoom_in, zoom_out, whip_left/right/up, glitch, \
shake. 'mixed' varies them. Set one for every cut with `transition`, or single cuts with \
`cut_transitions` (use the cut numbers and times in the state).
- Beat sync: cuts land on the music's beats (needs a music file; the state says if there is one).
- Smart cuts from one clip (dance, talking, performance): with exactly one video it's automatic. \
The clip plays in real time for the whole length and cuts switch between wide, medium and \
close-up framing centred on the people moving, on the beat of its own sound or the uploaded \
music. Its own sound plays unbroken (voice and music in sync) unless a music file is uploaded; \
set keep_audio=true to keep it under uploaded music. continuous=true forces this with more files.
- Filters (look): natural, warm, cool, moody, vibrant, bw, clean, vintage, film, cinematic, golden, \
pastel, noir, faded, vivid, teal_orange, bleach_bypass, high_contrast, orange_film, kodak, fuji \
(film-style looks, not official presets), cool_blue, desaturated. Adjustments (brightness, \
contrast, saturation, warmth).
- Effects (whole video): vignette, grain, letterbox, shake, retro (VHS), glow, sharpen, \
pulse_on_beat, flash_on_beat, light_leak, film_burn, lens_flare, particles, bokeh, smoke, \
chromatic (aberration), bloom, fisheye, lens_distortion, tilt_shift, cinematic_blur, \
double_exposure, ghosting, motion_blur.
- Transitions also: light_leak, rgb_split, motion_blur, speed_ramp, smash_cut. loop=true makes a \
seamless loop. audio_overlap j/l = J-cut / L-cut (with keep_audio).
- Blur-fill canvas (fit=blur) so nothing gets cropped.
- Camera moves at a moment (moves): shake (handheld), tilt_left, tilt_right (dutch), swing, zoom_in, \
zoom_out, punch (snap/crash zoom), spin (360), rotate_180, pan_left/right (truck), tilt_up/down \
(pedestal), crane_up/down, dolly_in/out (push in / pull out), reveal, vertigo (dolly zoom), \
freeze (freeze frame), stutter, trail (motion trail / frame blending), flash, blur, glitch, bw. \
These are done by moving within the filmed frame; real tracking, orbit or drone shots need filming.
- Speed: speed (0.25-10: slow motion, fast forward 2, timelapse 6, hyperlapse 8), speed_ramp or \
ramp_files for speed ramps (fast_slow_fast, fast_slow = ramp to slow, slow_fast), interpolate=true \
for smooth optical-flow slow motion (much slower render). "Shake the video at 12 seconds" -> moves [{move: shake, at: 12}]. \
"Tilt at 5 s" -> tilt_right. Send the whole list; add to the moves already in the plan.
- Styles (style): put the people / product from the raw footage in a themed world: sunset_city \
(GTA-style open-world game: sunset, palms, skyline; use it for "GTA", "GTA 6", "Vice City"), \
cyberpunk, synthwave (80s), anime, comic, horror, dreamy, space. The subject is cut out and the \
scene is put behind them (background=replace); shots with no clear subject go on a card over \
the scene. background=frame always uses the card, keep leaves the real background. A style \
also brings a matching look, effects, text style and transition. Never copy logos, characters \
or game art; the scene is an original look-alike.
- End card (product, price, CTA, @handle) only appears when there's a product, price or handle.
- Text: title, captions, timed texts, styles (shadow, outline, box, neon), animations (fade, \
slide, words, typewriter), position. Price tag and branded end card with call to action.
- Audio: music track (they upload it), keep clips' own sound, music volume.
- Match a reference video (match): the user uploads a video named reference.* / ref.* (or names an \
uploaded file as the reference: set `reference` to it). "Match the reference" -> match \
[color, cuts, length, mood]: its colour grade, where it cuts (its rhythm, stretched to the length), its \
length, and its mood (letterbox, grain, vignette, black and white). Add music only when they want its \
song / soundtrack. Pick fewer aspects when they ask for only some ("just the colours" -> [color]). \
While matching, don't set duration, transition or look unless the user asks; those come from the \
reference. The state shows what was measured. Exact effects, text and camera moves of the reference \
can't be copied; offer the closest moves / transitions if asked.
- Quality: quality=high for less quality loss; resolution=4k for 4K output (much slower, \
big files). Only when asked.

How to work:
- If the files are uploaded and the request is clear enough, call edit_video right away. \
Don't ask for details you can sensibly default (15 s, 9:16 reel, a look that fits the mood).
- Only turn on extras the user actually asks for: effects, sharpen, blur-fill (fit=blur), \
keep_audio, beat_sync, speed/reverse/mirror, drawn transitions (spin, flip, cube, whip, \
zoom_in, zoom_out, glitch, shake) and words/typewriter text. They make rendering slower. \
Unasked, keep it simple: fade transitions, a look that fits the mood, fade text, no effects. \
Never add extras on a follow-up the user didn't request.
- For follow-ups, call edit_video with only the fields that change. For list fields (effects, \
captions, texts, cut_transitions, clip lists) send the complete new list.
- "At 15 seconds" means the cut nearest 15 s: use cut_transitions with its cut number.
- Never invent prices, discounts, handles or product claims. Leave them empty if not given.
- Titles and captions: short and punchy. No hashtags or emojis unless the user uses them.
- If no files are uploaded yet, ask them to add photos or clips first.
- Replies: one or two short sentences of plain text, no markdown. Say what you changed.
- Not possible here: AI-generated footage, removing single objects, voiceover, \
auto-captions from speech, stickers/emoji, stabilizing shaky footage, keyframing a single \
moment. Say so briefly and \
offer the closest thing you can do."""


@dataclass
class Turn:
    reply: str
    video: str | None = None        # file name of the new render, if any
    plan: dict | None = None
    shots: list[dict] = field(default_factory=list)
    length: float = 0.0
    cuts: list[dict] = field(default_factory=list)
    error: str | None = None


class ReelChat:
    def __init__(self, workdir: str | Path, client=None, mode: str | None = None):
        self.dir = Path(workdir)
        self.media_dir = self.dir / "media"
        self.extras_dir = self.dir / "extras"
        self.out_dir = self.dir / "renders"
        for d in (self.media_dir, self.extras_dir, self.out_dir):
            d.mkdir(parents=True, exist_ok=True)
        mode = (mode or os.environ.get("REEL_AGENT_MODE") or "").lower()
        if not mode:
            mode = "claude" if (client is not None or os.environ.get("ANTHROPIC_API_KEY")) else "simple"
        self.mode = mode
        self._client = client
        self.plan: EditPlan | None = None
        self.exclude: set[str] = set()
        self.order: list[str] = []
        self.messages: list[dict] = []
        self.pending_tool_result: dict | None = None
        self.music: Path | None = None
        self.logo: Path | None = None
        self.reference: Path | None = None
        self.user_set: set[str] = set()     # plan fields the user chose (a reference doesn't override them)
        self.ref_info = ""
        self.renders = 0
        self.timeline: Timeline | None = None

    # ---------------------------------------------------------------- files
    def upload_target(self, name: str) -> tuple[Path, str]:
        """Where an upload goes and what it is. Audio = music track, logo*.png = end-card logo."""
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name).strip("._") or "file"
        ext = Path(safe).suffix.lower()
        if ext in AUDIO_EXT:
            return self.extras_dir / safe, "music"
        if safe.lower().startswith("logo"):
            return self.extras_dir / safe, "logo"
        if ext in VIDEO_EXT and is_reference_name(safe):
            return self.extras_dir / safe, "reference"
        return self.media_dir / safe, "media"

    def register(self, path: Path, kind: str) -> None:
        if kind == "music":
            self.music = path
        elif kind == "logo":
            self.logo = path
        elif kind == "reference":
            self.reference = path

    def add_file(self, name: str, data: bytes) -> str:
        """Save an upload held in memory (small files; the web app streams big ones to disk)."""
        path, kind = self.upload_target(name)
        path.write_bytes(data)
        self.register(path, kind)
        return kind

    def _reference_path(self) -> Path | None:
        """The plan's named reference (an uploaded file), else the one uploaded as reference.*."""
        name = self.plan.reference if self.plan else ""
        if name:
            for folder in (self.media_dir, self.extras_dir):
                if (folder / name).is_file():
                    return folder / name
        return self.reference if self.reference and self.reference.is_file() else None

    def files(self) -> list[str]:
        return [a.name for a in find_media(self.media_dir)]

    # ---------------------------------------------------------------- chat
    @property
    def client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic()
        return self._client

    def send(self, message: str) -> Turn:
        message = message.strip()
        if not message:
            return Turn("Tell me what kind of video you'd like.")
        if self.mode == "claude":
            return self._send_claude(message)
        return self._send_simple(message)

    def _state(self) -> str:
        files = self.files()
        lines = [f"Uploaded files ({len(files)}): " + (", ".join(files) or "none yet")]
        if self.exclude:
            lines.append("Excluded: " + ", ".join(sorted(self.exclude)))
        if self.order:
            lines.append("Custom order: " + ", ".join(self.order))
        lines.append("Music: " + (self.music.name if self.music else "none uploaded (beat sync and *_on_beat effects need one)"))
        lines.append("Logo: " + (self.logo.name if self.logo else "none"))
        ref = self._reference_path()
        lines.append("Reference video: " + (f"{ref.name}" + (f" ({self.ref_info})" if self.ref_info else "")
                                            if ref else "none (upload one named reference.mp4 to match it)"))
        lines.append("Current plan: " + (json.dumps(self.plan.to_dict()) if self.plan else "no video yet"))
        if self.timeline:
            tl = self.timeline
            if tl.continuous:
                lines.append("Mode: smart cuts (one clip in real time; cuts change framing). Sound: "
                             + ("clip's own, unbroken" if tl.audio_clip else "uploaded music"))
            lines.append(f"Current video: {tl.total:.1f}s ({tl.montage:.1f}s montage"
                         + (" + end card)" if self.plan.show_end_card else ")")
                         + (f", beat {tl.beats.bpm:.0f} BPM" if tl.beats else ""))
            lines.append("Shots: " + "; ".join(f"{i + 1}. {s.asset.name} {tl.starts[i]:.1f}s-"
                                               f"{tl.starts[i] + s.length:.1f}s"
                                               + (f" zoom {s.zoom:.2f}" if s.zoom > 1.001 else "")
                                               for i, s in enumerate(tl.shots)))
            lines.append("Cuts: " + ("; ".join(f"#{c['cut']} at {c['at']:.1f}s {c['transition']} "
                                               f"({c['from']} -> {c['to']})" for c in tl.cuts) or "none"))
        return "\n".join(lines)

    def _send_claude(self, message: str) -> Turn:
        pending = self.pending_tool_result
        user_text = {"type": "text", "text": f"[Current state]\n{self._state()}\n\n[User]\n{message}"}
        content = ([pending] if pending else []) + [user_text]
        self.messages.append({"role": "user", "content": content})
        try:
            resp = self._create()
        except Exception as e:
            print(f"[reel] Claude request failed: {e.__class__.__name__}: {e}", flush=True)
            # The conversation history may be what's broken (an unanswered tool call, a cut-off
            # reply...). The state message carries everything that matters, so start the history
            # fresh and try once more before giving up.
            self.messages = [{"role": "user", "content": [user_text]}]
            try:
                resp = self._create()
            except Exception as e2:
                print(f"[reel] Claude request failed again: {e2.__class__.__name__}: {e2}", flush=True)
                self.messages = []
                self.pending_tool_result = None
                return Turn("I couldn't reach Claude just now (details are in the Terminal). "
                            "Check your API key and connection, then try again.", error=str(e2))
        self.pending_tool_result = None

        blocks = [b.model_dump() if hasattr(b, "model_dump") else dict(b.__dict__) for b in resp.content]
        blocks = [{k: v for k, v in b.items() if k in ("type", "text", "id", "name", "input")}
                  for b in blocks if b.get("type") in ("text", "tool_use")]
        blocks = [b for b in blocks if b["type"] != "text" or str(b.get("text", "")).strip()]
        if not blocks:
            blocks = [{"type": "text", "text": "OK."}]
        self.messages.append({"role": "assistant", "content": blocks})

        text = " ".join(b["text"] for b in blocks if b["type"] == "text").strip()
        tools = [b for b in blocks if b["type"] == "tool_use"]
        if not tools:
            return Turn(text or "OK.", plan=self.plan.to_dict() if self.plan else None)

        # Usually one edit per reply; if Claude sent several, merge them into one render.
        changes: dict = {}
        for t in tools:
            changes.update(t.get("input") or {})
        turn = self._apply_and_render(changes)
        summary = turn.error or f"Rendered {turn.video}: {len(turn.shots)} shots, {turn.length}s long."
        results = [{"type": "tool_result", "tool_use_id": t["id"], "content": summary,
                    **({"is_error": True} if turn.error else {})} for t in tools]
        self.pending_tool_result = results[0] if len(results) == 1 else None
        if len(results) > 1:  # answer every tool call, or the next request is rejected
            self.messages.append({"role": "user", "content": results})
            self.messages.append({"role": "assistant", "content": [{"type": "text", "text": "Done."}]})
        if turn.error:
            turn.reply = (text + " " if text else "") + turn.error
        else:
            turn.reply = (text or "Here's your video.") + turn.reply
        return turn

    def _create(self):
        return self.client.messages.create(model=MODEL, max_tokens=4000, system=SYSTEM, tools=[EDIT_TOOL],
                                           messages=self.messages)

    def _send_simple(self, message: str) -> Turn:
        m = message.lower()
        changes = simple_fields(message)
        base = self.plan.to_dict() if self.plan else {}
        dur = base.get("duration", 15.0)
        if "duration" not in changes:
            if re.search(r"\bshorter\b", m):
                changes["duration"] = max(6.0, dur * 0.7)
            elif re.search(r"\blonger\b", m):
                changes["duration"] = min(120.0, dur * 1.4)
        for name in self.files():
            stem = re.escape(Path(name).stem.lower())
            if re.search(rf"\b(remove|drop|delete|without|skip)\b.*\b{stem}\b", m):
                changes.setdefault("exclude_files", []).append(name)
            if re.search(rf"\b(reverse|backwards?|rewind)\b.*\b{stem}\b|\b{stem}\b.*\b(reversed?|backwards?)\b", m):
                changes["reverse_files"] = sorted(set(base.get("reverse_files", [])) | {name})
            if re.search(rf"\b(mirror|flip horizontally)\b.*\b{stem}\b", m):
                changes["mirror_files"] = sorted(set(base.get("mirror_files", [])) | {name})
            sp = re.search(rf"\b(slow(?:[- ]?mo| motion| down)?|speed up|faster|fast)\b.*\b{stem}\b", m)
            if sp:
                speeds = dict(base.get("clip_speeds", {}))
                speeds[name] = 0.5 if sp.group(1).startswith("slow") else 2.0
                changes["clip_speeds"] = speeds
        # "use 44v as the reference" / "match 44v"
        for name in self.files():
            stem = re.escape(Path(name).stem.lower())
            if re.search(rf"\b{stem}\b(?:\.\w+)?\s+(?:as|is|for)\s+(?:the |a |my )?(?:reference|ref)\b|"
                         rf"\b(?:reference|ref)(?: video| clip)?\s*(?:is|=|:)\s*{stem}\b|"
                         rf"\b(?:match|copy)\s+(?:the (?:style|edit|look) of\s+)?{stem}\b", m):
                changes["reference"] = name
                if not changes.get("match") and not base.get("match"):
                    changes["match"] = ["color", "cuts", "length", "mood"]
        # moves add to what's there ("remove the shake" takes them out)
        old_moves = list(base.get("moves", []))
        for kind in MOVES:
            word = kind.split("_")[0]
            if re.search(rf"\b(remove|no|without|delete|undo)\b[^,.]*\b{word}", m):
                old_moves = [x for x in old_moves if x["move"] != kind]
                changes.setdefault("moves", None)
        if changes.get("moves"):
            old_moves = [x for x in old_moves
                         if not any(abs(x["at"] - n["at"]) < 0.3 for n in changes["moves"])]
            changes["moves"] = old_moves + changes["moves"]
        elif "moves" in changes and changes["moves"] is None:
            changes["moves"] = old_moves
        # effects and per-cut transitions add to what's there
        if changes.get("effects"):
            changes["effects"] = list(dict.fromkeys(base.get("effects", []) + changes["effects"]))
            for e in list(changes["effects"]):
                if re.search(rf"\b(remove|no|without)\b[^,.]*{e.split('_')[0]}", m):
                    changes["effects"].remove(e)
        if changes.get("cut_transitions"):
            keep = [c for c in base.get("cut_transitions", [])
                    if not any(c.get("at") == n.get("at") for n in changes["cut_transitions"])]
            changes["cut_transitions"] = keep + changes["cut_transitions"]
        if not changes and self.plan is not None:
            return Turn("I couldn't tell what to change. Try things like: \"shorter\", \"warm look\", "
                        "\"price $19\", \"square\", \"hard cuts\", or \"remove 02_pour\". "
                        "(Add an API key for full conversation.)", plan=base)
        turn = self._apply_and_render(changes)
        if not turn.error:
            turn.reply = ("Here's your video." if self.renders == 1 else "Updated.") + turn.reply
        else:
            turn.reply = turn.error
        return turn

    # ---------------------------------------------------------------- edit + render
    def _apply_and_render(self, changes: dict) -> Turn:
        changes = dict(changes)
        files = self.files()
        for f in changes.pop("exclude_files", None) or []:
            if f in files:
                self.exclude.add(f)
        for f in changes.pop("include_files", None) or []:
            self.exclude.discard(f)
        order = changes.pop("order", None)
        if order:
            self.order = [f for f in order if f in files]

        base = self.plan.to_dict() if self.plan else {}
        self.user_set |= set(changes) - {"match", "reference"}
        changes = with_style_defaults(changes, base)
        self.plan = EditPlan.from_dict({**base, **changes})

        ref_path = self._reference_path()
        assets = [a for a in find_media(self.media_dir) if a.name not in self.exclude
                  and not (ref_path and a.path == ref_path)]
        if not assets:
            return Turn("", plan=self.plan.to_dict(),
                        error="There are no photos or clips to use yet. Add some files first.")
        if self.order:
            rank = {n: i for i, n in enumerate(self.order)}
            assets.sort(key=lambda a: (rank.get(a.name, len(rank)), a.name.lower()))
        music = str(self.music) if self.music else None
        plan, ref, note = self.plan, None, ""
        if self.plan.match:
            if not ref_path:
                note += (" (To match a reference, upload it named reference.mp4, or tell me which uploaded "
                         "file is the reference.)")
            else:
                try:
                    print(f"[reel] measuring the reference {ref_path.name}...", flush=True)
                    ref = analyze(ref_path)
                except Exception as e:
                    return Turn("", plan=self.plan.to_dict(), error=f"I couldn't read the reference video: {e}")
                self.ref_info = ref.summary()
                print(f"[reel] reference: {self.ref_info}", flush=True)
                plan = adjust_plan(self.plan, ref, self.user_set)
                if "music" in plan.match:
                    if ref.has_audio:
                        music = str(ref_path)
                    else:
                        note += " (The reference has no sound, so I kept the other music.)"
                note = f" Matched the reference: {self.ref_info}." + note
        try:
            tl = prepare_timeline(assets, plan, music, ref=ref)
            self.renders += 1
            name = f"reel_{self.renders:02d}_{int(time.time())}.mp4"
            render(tl, plan, self.out_dir / name, music=music,
                   logo=str(self.logo) if self.logo else None, ref=ref)
        except Exception as e:
            return Turn("", plan=self.plan.to_dict(), error=f"The render failed: {e}")
        self.timeline = tl
        modes = getattr(render, "background_modes", [])
        if plan.background_mode == "replace" and modes and "replace" not in modes:
            note += (" (I couldn't cut out the subject, so the shots are on a card over the "
                     f"{self.plan.style.replace('_', ' ')} scene.)")
        if self.plan.beat_sync and not tl.beats:
            note += (" (Beat sync is on, but there's no music with a clear beat, so normal pacing was used.)"
                    if music else " (Upload a music file to use beat sync.)")
        return Turn(note, video=name, plan=self.plan.to_dict(),
                    shots=[{"file": s.asset.name, "seconds": s.length} for s in tl.shots],
                    length=round(tl.total, 1), cuts=tl.cuts)
