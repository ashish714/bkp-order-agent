"""The edit plan: everything the renderer needs to know, in one object.

Both planners (simple keyword mode and Claude mode) produce an EditPlan.
The renderer only ever reads an EditPlan, so it never has to understand
the user's free-text description.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

FORMATS = {
    "reel": (1080, 1920),      # 9:16 Instagram Reels / TikTok / Shorts
    "square": (1080, 1080),    # 1:1 feed post
    "portrait": (1080, 1350),  # 4:5 feed post
    "youtube": (1920, 1080),   # 16:9
}

# Color filters (CapCut "Filters").
LOOKS = ("natural", "warm", "cool", "moody", "vibrant", "bw", "clean",
         "vintage", "film", "cinematic", "golden", "pastel", "noir", "faded", "vivid",
         "sunset", "neon", "anime", "comic", "horror",
         "teal_orange", "bleach_bypass", "high_contrast", "orange_film", "kodak", "fuji", "cool_blue", "desaturated")

# Transitions. Names CapCut users know map onto ffmpeg's xfade transitions or
# onto custom ones drawn frame by frame (see transitions.py).
NATIVE_TRANSITIONS = {
    "fade": "fade", "dissolve": "dissolve", "fade_black": "fadeblack", "flash": "fadewhite",
    "slide_left": "slideleft", "slide_right": "slideright", "slide_up": "slideup", "slide_down": "slidedown",
    "push_left": "smoothleft", "push_right": "smoothright", "push_up": "smoothup", "push_down": "smoothdown",
    "wipe_left": "wipeleft", "wipe_right": "wiperight", "wipe_up": "wipeup", "wipe_down": "wipedown",
    "cover_left": "coverleft", "cover_right": "coverright", "reveal_left": "revealleft", "reveal_right": "revealright",
    "zoom": "zoomin", "circle_open": "circleopen", "circle_close": "circleclose", "radial": "radial",
    "pixelize": "pixelize", "blur": "hblur", "squeeze": "squeezeh", "slice": "hlslice", "wind": "hlwind",
    "door_open": "vertopen", "door_close": "vertclose", "diagonal": "diagtl", "grayscale_fade": "fadegrays",
}
CUSTOM_TRANSITIONS = ("spin", "spin_left", "flip", "flip_up", "zoom_in", "zoom_out", "whip_left",
                      "whip_right", "whip_up", "glitch", "shake", "cube_left", "cube_right",
                      "light_leak", "rgb_split", "motion_blur", "speed_ramp", "smash_cut")
TRANSITIONS = ("auto", "cut", "mixed") + tuple(NATIVE_TRANSITIONS) + CUSTOM_TRANSITIONS
ALIASES = {"slide": "slide_left", "wipe": "wipe_left", "whip": "whip_left", "cube": "cube_left",
           "turn": "flip", "rotate": "spin", "white_flash": "flash", "dip_to_black": "fade_black",
           "crossfade": "fade", "push": "push_left", "zoom_blur": "zoom_in", "none": "cut", "hard_cut": "cut",
           "jump_cut": "cut", "cross_dissolve": "dissolve", "dip_to_white": "flash", "swipe": "slide_left",
           "light_leaks": "light_leak", "chromatic": "rgb_split", "smash": "smash_cut", "speed_ramp_transition": "speed_ramp",
           "spin_360": "spin", "zoom_transition": "zoom_in", "radial_zoom": "zoom_in", "spin_zoom": "spin",
           "3d_rotation": "cube_left", "3d_flip": "flip", "flip_180": "flip", "whip_pan": "whip_left"}

# Effects (CapCut "Effects"). *_on_beat ones need music.
EFFECTS = ("vignette", "grain", "letterbox", "shake", "retro", "glow", "sharpen",
           "pulse_on_beat", "flash_on_beat",
           # light overlays (screen-blended loops)
           "light_leak", "film_burn", "lens_flare", "particles", "bokeh", "smoke",
           # lens and blend effects
           "chromatic", "bloom", "fisheye", "lens_distortion", "tilt_shift", "cinematic_blur",
           "double_exposure", "ghosting", "motion_blur")

# Camera moves at a moment in the video ("shake at 12 s", "tilt at 5 s"). Default seconds each.
MOVES = {
    "shake": 0.8, "tilt_left": 1.2, "tilt_right": 1.2, "swing": 1.4, "zoom_in": 1.2, "zoom_out": 1.0,
    "punch": 0.4, "spin": 0.8, "flash": 0.35, "blur": 0.8, "glitch": 0.5, "bw": 1.5,
    "pan_left": 2.0, "pan_right": 2.0, "tilt_up": 2.0, "tilt_down": 2.0, "crane_up": 2.5, "crane_down": 2.5,
    "dolly_in": 3.0, "dolly_out": 2.5, "rotate_180": 1.5, "reveal": 1.2, "vertigo": 2.5,
    "freeze": 1.0, "stutter": 1.0, "trail": 1.5,
}
MOVE_ALIASES = {"tilt": "tilt_right", "rotate": "tilt_right", "dutch": "tilt_right", "camera_shake": "shake",
                "zoom": "zoom_in", "zoom_pop": "punch", "pop": "punch", "bounce": "punch",
                "white_flash": "flash", "black_and_white": "bw", "grayscale": "bw", "rock": "swing",
                "wobble": "swing", "rgb_split": "glitch", "spin_360": "spin",
                "pan": "pan_right", "truck_left": "pan_left", "truck_right": "pan_right",
                "pedestal_up": "tilt_up", "pedestal_down": "tilt_down", "crane": "crane_up", "jib": "crane_up",
                "dolly": "dolly_in", "push_in": "dolly_in", "pull_out": "dolly_out", "crash_zoom": "punch",
                "snap_zoom": "punch", "whip_zoom": "punch", "handheld": "shake", "dutch_angle": "tilt_right",
                "flip_180": "rotate_180", "upside_down": "rotate_180", "freeze_frame": "freeze",
                "dolly_zoom": "vertigo", "motion_trail": "trail", "frame_blending": "trail", "echo": "trail",
                "choppy": "stutter", "rotation_reveal": "reveal"}

# Styles: a themed background behind the people / product in the raw footage, plus the matching
# look, effects, text and transitions. Background replacement needs onnxruntime (see backgrounds.py).
STYLES = {
    "sunset_city": {"label": "sunset city (GTA-style open-world game)", "look": "sunset",
                    "effects": ["vignette"], "text_style": "outline", "transition": "whip_left"},
    "cyberpunk": {"label": "cyberpunk neon city", "look": "neon", "effects": ["glow"],
                  "text_style": "neon", "transition": "glitch"},
    "synthwave": {"label": "80s synthwave", "look": "sunset", "effects": ["glow"],
                  "text_style": "neon", "transition": "flash"},
    "anime": {"label": "anime sky", "look": "anime", "effects": [], "text_style": "outline",
              "transition": "flash"},
    "comic": {"label": "comic book", "look": "comic", "effects": [], "text_style": "box",
              "transition": "slide_left"},
    "horror": {"label": "horror night", "look": "horror", "effects": ["grain", "vignette"],
               "text_style": "shadow", "transition": "fade_black"},
    "dreamy": {"label": "dreamy pastel", "look": "pastel", "effects": ["glow"], "text_style": "shadow",
               "transition": "dissolve"},
    "space": {"label": "outer space", "look": "cinematic", "effects": ["vignette"], "text_style": "neon",
              "transition": "fade"},
}
STYLE_ALIASES = {"gta": "sunset_city", "gta_6": "sunset_city", "gta6": "sunset_city", "gta_vi": "sunset_city",
                 "vice_city": "sunset_city", "miami": "sunset_city", "los_santos": "sunset_city",
                 "neon_city": "cyberpunk", "80s": "synthwave", "retrowave": "synthwave", "outrun": "synthwave",
                 "cartoon": "comic", "comic_book": "comic", "spooky": "horror", "scary": "horror",
                 "halloween": "horror", "galaxy": "space", "cosmic": "space", "pastel": "dreamy"}
BACKGROUNDS = ("auto", "keep", "replace", "frame")
QUALITIES = ("standard", "high")
MAX_DURATION = 120.0                # seconds of montage (2 minutes); the end card adds ~2 s
RESOLUTIONS = ("1080", "4k")

PACES = ("slow", "medium", "fast")
TEXT_STYLES = ("shadow", "outline", "box", "neon")
TEXT_ANIMATIONS = ("fade", "slide", "words", "typewriter")
POSITIONS = ("top", "center", "bottom")


def norm_transition(name: str) -> str:
    n = str(name or "").strip().lower().replace("-", "_").replace(" ", "_")
    n = ALIASES.get(n, n)
    return n if n in TRANSITIONS else "auto"


def norm_move(name: str) -> str | None:
    n = str(name or "").strip().lower().replace("-", "_").replace(" ", "_")
    n = MOVE_ALIASES.get(n, n)
    return n if n in MOVES else None


RAMPS = ("fast_slow_fast", "fast_slow", "slow_fast")


def norm_ramp(name) -> str:
    n = str(name or "").strip().lower().replace("-", "_").replace(" ", "_")
    n = {"ramp": "fast_slow_fast", "speed_ramp": "fast_slow_fast", "ramp_to_slow": "fast_slow",
         "ramp_to_fast": "slow_fast", "true": "fast_slow_fast"}.get(n, n)
    return n if n in RAMPS else ""


def norm_style(name: str) -> str:
    n = str(name or "").strip().lower().replace("-", "_").replace(" ", "_")
    n = STYLE_ALIASES.get(n, n)
    return n if n in STYLES else ""


def style_defaults(style: str) -> dict:
    """Plan fields a style sets, unless the user chose them."""
    st = STYLES.get(norm_style(style))
    return {k: (list(v) if isinstance(v, list) else v) for k, v in st.items() if k != "label"} if st else {}


@dataclass
class EditPlan:
    format: str = "reel"
    duration: float = 15.0          # target length of the montage, seconds (end card is extra)
    look: str = "natural"
    transition: str = "auto"        # default for every cut: auto = fades (hard cuts for one-clip smart cuts)
    transition_duration: float = 0.5
    cut_transitions: list[dict] = field(default_factory=list)  # [{"cut": 3, "transition": "spin"}]
    pace: str = "medium"
    speed: float = 1.0              # <1 = slow motion for every video clip, up to 10 = timelapse
    speed_ramp: str = ""            # every video clip: fast_slow_fast, fast_slow (ramp to slow), slow_fast
    ramp_files: dict[str, str] = field(default_factory=dict)  # per clip: {"44.mov": "fast_slow_fast"}
    interpolate: bool = False       # smooth slow motion: make the in-between frames (optical flow, slow)
    beat_sync: bool = False         # land cuts on the music's beats
    continuous: bool | None = None  # one clip in real time with smart framing cuts (None = auto for a single clip)

    # Adjustments, -1..1 (0 = unchanged)
    brightness: float = 0.0
    contrast: float = 0.0
    saturation: float = 0.0
    warmth: float = 0.0
    effects: list[str] = field(default_factory=list)
    fit: str = "crop"               # "crop" fills the frame; "blur" shows the whole shot on a blurred copy
    moves: list[dict] = field(default_factory=list)  # [{"move": "shake", "at": 12, "duration": 0.8, "strength": 1}]

    # Style: themed background behind the subject ("gta 6 style")
    style: str = ""
    background: str = "auto"        # auto = replace when a style is set; keep; replace; frame (footage in a card)

    # Per-clip edits, keyed by file name
    clip_speeds: dict[str, float] = field(default_factory=dict)
    reverse_files: list[str] = field(default_factory=list)
    mirror_files: list[str] = field(default_factory=list)

    # Audio
    keep_audio: bool = False        # keep the clips' own sound
    music_volume: float = 0.8
    audio_overlap: str = ""         # "j" = next clip's sound starts early (J-cut), "l" = sound runs on (L-cut)
    loop: bool = False              # seamless loop: the end blends back into the start

    # Text
    title: str = ""                 # big text over the opening shot
    product: str = ""               # product name (end card + price tag)
    price: str = ""                 # e.g. "$29" or "₹1,499"
    cta: str = "Shop now"           # end-card call to action
    handle: str = ""                # e.g. "@lorven.interio"
    captions: list[str] = field(default_factory=list)  # short lines spread over the middle shots
    texts: list[dict] = field(default_factory=list)    # [{"text", "at", "duration", "position"}]
    text_style: str = "shadow"
    text_animation: str = "fade"
    caption_position: str = "bottom"

    brand_color: str = "#111111"    # end card + price tag background
    text_color: str = "#FFFFFF"
    end_card: bool = True
    drop_blurry: bool = True

    # Output quality: "high" encodes in-between clips near-lossless and the final file sharper.
    quality: str = "standard"
    resolution: str = "1080"        # "4k" doubles the size (2160x3840 for a reel); always high quality

    # Match a reference video: which parts to copy (color, cuts, length, mood, music)
    match: list[str] = field(default_factory=list)
    reference: str = ""             # uploaded file to use as the reference ("" = the one named reference.*)

    def __post_init__(self) -> None:
        self.format = self.format if self.format in FORMATS else "reel"
        self.look = self.look if self.look in LOOKS else "natural"
        self.transition = norm_transition(self.transition)
        self.pace = self.pace if self.pace in PACES else "medium"
        self.duration = float(min(max(_num(self.duration, 15), 5.0), MAX_DURATION))
        self.transition_duration = float(min(max(_num(self.transition_duration, 0.5), 0.2), 1.2))
        self.speed = float(min(max(_num(self.speed, 1), 0.25), 10.0))
        self.speed_ramp = norm_ramp(self.speed_ramp)
        self.ramp_files = {str(k): norm_ramp(v) or "fast_slow_fast" for k, v in (self.ramp_files or {}).items()}
        self.interpolate = bool(self.interpolate)
        for k in ("brightness", "contrast", "saturation", "warmth"):
            setattr(self, k, float(min(max(_num(getattr(self, k), 0), -1.0), 1.0)))
        self.music_volume = float(min(max(_num(self.music_volume, 0.8), 0.0), 1.0))
        self.audio_overlap = str(self.audio_overlap or "").lower().replace("-cut", "").replace("_cut", "")
        self.audio_overlap = self.audio_overlap if self.audio_overlap in ("j", "l") else ""
        self.loop = bool(self.loop)
        self.fit = self.fit if self.fit in ("crop", "blur") else "crop"
        self.quality = self.quality if self.quality in QUALITIES else "standard"
        r = str(self.resolution or "").lower().replace(" ", "")
        self.resolution = "4k" if r in ("4k", "2160", "2160p", "uhd") else "1080"
        if self.resolution == "4k":
            self.quality = "high"
        self.style = norm_style(self.style)
        aspects = ("color", "cuts", "length", "mood", "music")
        alias = {"colour": "color", "colors": "color", "colours": "color", "grade": "color", "cut": "cuts",
                 "pace": "cuts", "rhythm": "cuts", "duration": "length", "audio": "music", "song": "music",
                 "all": "*", "everything": "*", "style": "*"}
        match = []
        for a in ([self.match] if isinstance(self.match, str) else (self.match or [])):
            a = alias.get(str(a).lower().strip(), str(a).lower().strip())
            match += ["color", "cuts", "length", "mood"] if a == "*" else [a] if a in aspects else []
        self.match = list(dict.fromkeys(match))
        self.reference = str(self.reference or "").strip()[:200]
        self.background = self.background if self.background in BACKGROUNDS else "auto"
        moves = []
        for m in self.moves or []:
            if not isinstance(m, dict) or m.get("at") is None:
                continue
            kind = norm_move(m.get("move") or m.get("type") or "")
            if not kind:
                continue
            moves.append({
                "move": kind,
                "at": round(max(0.0, _num(m["at"], 0)), 2),
                "duration": round(min(max(_num(m.get("duration"), MOVES[kind]), 0.2), 10.0), 2),
                "strength": round(min(max(_num(m.get("strength"), 1), 0.2), 2.5), 2),
            })
        self.moves = sorted(moves, key=lambda m: m["at"])[:20]
        self.effects = list(dict.fromkeys(e for e in (self.effects or []) if e in EFFECTS))
        self.text_style = self.text_style if self.text_style in TEXT_STYLES else "shadow"
        self.text_animation = self.text_animation if self.text_animation in TEXT_ANIMATIONS else "fade"
        self.caption_position = self.caption_position if self.caption_position in POSITIONS else "bottom"
        self.brand_color = _hex(self.brand_color, "#111111")
        self.text_color = _hex(self.text_color, "#FFFFFF")
        self.captions = [str(c)[:60] for c in (self.captions or [])][:8]
        for name in ("title", "product", "price", "cta", "handle"):
            setattr(self, name, str(getattr(self, name) or "").strip()[:60])

        cuts = []
        for c in self.cut_transitions or []:
            if not isinstance(c, dict) or not c.get("transition"):
                continue
            item = {"transition": norm_transition(c["transition"])}
            if c.get("cut") is not None:
                item["cut"] = int(_num(c["cut"], 1))
            elif c.get("at") is not None:
                item["at"] = float(_num(c["at"], 0))
            else:
                continue
            cuts.append(item)
        self.cut_transitions = cuts

        self.clip_speeds = {str(k): float(min(max(_num(v, 1), 0.25), 10.0))
                            for k, v in (self.clip_speeds or {}).items()}
        self.reverse_files = [str(f) for f in (self.reverse_files or [])]
        self.mirror_files = [str(f) for f in (self.mirror_files or [])]

        texts = []
        for t in self.texts or []:
            if isinstance(t, dict) and str(t.get("text", "")).strip():
                texts.append({
                    "text": str(t["text"]).strip()[:80],
                    "at": max(0.0, float(_num(t.get("at"), 0))),
                    "duration": float(min(max(_num(t.get("duration"), 2.5), 0.5), 30)),
                    "position": t.get("position") if t.get("position") in POSITIONS else "center",
                })
        self.texts = texts[:10]

    @property
    def show_end_card(self) -> bool:
        """The end card sells something: only show it when there's a product, price or handle."""
        return self.end_card and bool(self.product or self.price or self.handle)

    @property
    def background_mode(self) -> str:
        """keep / replace / frame, after resolving auto."""
        if self.background == "auto":
            return "replace" if self.style else "keep"
        if self.background in ("replace", "frame") and not self.style:
            return "keep" if self.background == "replace" else "frame"
        return self.background

    @property
    def size(self) -> tuple[int, int]:
        W, H = FORMATS[self.format]
        return (W * 2, H * 2) if self.resolution == "4k" else (W, H)

    @property
    def shot_length(self) -> float:
        return {"slow": 3.2, "medium": 2.3, "fast": 1.5}[self.pace]

    def speed_for(self, name: str) -> float:
        return self.clip_speeds.get(name, self.speed)

    def ramp_for(self, name: str) -> str:
        return self.ramp_files.get(name, self.speed_ramp)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "EditPlan":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known and v is not None})


def _num(v, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _hex(value: str, default: str) -> str:
    v = str(value or "").strip()
    if not v.startswith("#"):
        v = "#" + v
    if len(v) == 4:
        v = "#" + "".join(c * 2 for c in v[1:])
    try:
        int(v[1:], 16)
    except ValueError:
        return default
    return v.upper() if len(v) == 7 else default
