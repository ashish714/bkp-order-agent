"""Turn a free-text description into an EditPlan.

simple_plan()  - keyword rules, no API key, free.
claude_plan()  - Claude reads the description (and the list of files) and
                 fills in the plan, so "cozy autumn vibe for our new candle,
                 $24, keep it short" just works.
make_plan()    - picks Claude when ANTHROPIC_API_KEY is set (or REEL_AGENT_MODE says so).
"""
from __future__ import annotations

import json
import os
import re

from .plan import (BACKGROUNDS, CUSTOM_TRANSITIONS, EFFECTS, FORMATS, LOOKS, MOVES, NATIVE_TRANSITIONS, PACES,
                   POSITIONS, STYLES, TEXT_ANIMATIONS, TEXT_STYLES, TRANSITIONS, EditPlan, style_defaults)

MODEL = "claude-opus-5-5"

COLOR_NAMES = {
    "black": "#111111", "white": "#FFFFFF", "red": "#D7263D", "pink": "#F06292",
    "orange": "#F28C28", "yellow": "#F4C430", "green": "#2E7D32", "teal": "#00897B",
    "blue": "#1E5EFF", "navy": "#1B2A49", "purple": "#6A1B9A", "gold": "#C9A227",
    "brown": "#6D4C41", "beige": "#D8C3A5", "cream": "#F3E9D2", "grey": "#555555", "gray": "#555555",
}


# ---------------------------------------------------------------- simple mode
def simple_plan(prompt: str) -> EditPlan:
    return EditPlan.from_dict(simple_fields(prompt))


# Camera moves people ask for at a moment: "shake the video at 12 seconds", "tilt left at 5s for 2 sec".
MOVE_WORDS = [  # most specific first: an earlier match claims its words
    ("vertigo", r"dolly[- ]?zoom|vertigo(?: effect| shot)?"),
    ("punch", r"\b(?:crash|snap|whip)[- ]?zoom|\bpunch(?:[- ]?in)?\b|\bzoom pop\b|\bpop zoom\b|\bbounce\b"),
    ("tilt_up", r"\btilt(?:s|ed|ing)?\s+(?:it\s+|the\s+\w+\s+)?up(?:wards?)?\b|\bpedestal\s+up\b"),
    ("tilt_down", r"\btilt(?:s|ed|ing)?\s+(?:it\s+|the\s+\w+\s+)?down(?:wards?)?\b|\bpedestal\s+down\b"),
    ("tilt_left", r"\btilt(?:s|ed|ing)?\b(?:\s+(?:it|the\s+\w+))?\s+(?:to\s+(?:the\s+)?)?left"),
    ("tilt_right", r"\btilt(?:s|ed|ing)?\b(?:\s+(?:it|the\s+\w+))?\s+(?:to\s+(?:the\s+)?)?right"),
    ("tilt_right", r"\btilt(?:s|ed|ing)?\b|\bdutch(?:[- ]angle)?\b"),
    ("pan_left", r"\b(?:pan|truck)(?:s|ned|ning|ing)?\s+(?:the\s+\w+\s+)?(?:to\s+(?:the\s+)?)?left"),
    ("pan_right", r"\b(?:pan|truck)(?:s|ned|ning|ing)?\b(?:\s+(?:the\s+\w+\s+)?(?:to\s+(?:the\s+)?)?right)?"),
    ("crane_down", r"\b(?:crane|jib)(?:\s+shot)?\s+down\b"),
    ("crane_up", r"\b(?:crane|jib)(?:\s+(?:shot|up))?\b"),
    ("dolly_out", r"\bdolly\s+out\b|\bpull(?:s|ing)? (?:back|out)\b"),
    ("dolly_in", r"\bdolly(?:\s+in)?\b|\bpush(?:es|ing)? in\b"),
    ("rotate_180", r"\b180\b|half (?:turn|rotation)|upside[- ]down"),
    ("reveal", r"\breveal(?: shot)?\b"),
    ("freeze", r"\bfreeze(?:[- ]frame)?\b"),
    ("stutter", r"\bstutter(?:ing)?\b|\bchoppy\b|stop[- ]motion"),
    ("trail", r"motion trails?|frame blend(?:ing)?|\btrails?\b|echo effect"),
    ("swing", r"\bswing(?:s|ing)?\b|\bwobble\b|\brock(?:ing)? (?:the |it)"),
    ("zoom_out", r"\bzoom(?:s|ing)?\s*out\b"),
    ("zoom_in", r"\bzoom(?:s|ing)?\s*in(?:to)?\b|\bzoom(?:s|ing)?\b(?!\s*out)"),
    ("spin", r"\b(?:spin|rotate|turn)(?:s|ning|ing)?\s+(?:it|the\s+(?:video|camera|clip|shot|screen|frame))|\b360\b"),
    ("shake", r"\bshak(?:e|es|ing|y)\b|\bcamera shake\b|\bjitter\b|\bhandheld\b"),
    ("flash", r"\bflash(?:es)?\b(?!\s+(?:transition|on))"),
    ("blur", r"\bblur(?:s|ry)?\b(?!\s*(?:transition|background|bg|fill))"),
    ("glitch", r"\bglitch(?:es|y)?\s+(?:it|the\s+(?:video|screen|frame)|effect)|\brgb split\b"),
    ("bw", r"black[ _](?:and|&)[ _]white|\bb&w\b|gr[ae]yscale|\bmonochrome\b"),
]
_TIME = (r"(?:\b(?:at|@|around|on|from)\s*(?:the\s*)?(?:(\d{1,2}):(\d{2})|(\d{1,3}(?:\.\d+)?)\s*"
         r"(?:s|sec|secs|second|seconds)?\b)(?:\s*mark)?)")
_FOR = r"\bfor\s+(\d{1,3}(?:\.\d+)?)\s*(?:s|sec|secs|second|seconds)\b"

STYLE_WORDS = [
    ("sunset_city", r"\bgta\s*(?:6|vi|v|5)?\b|grand theft|vice city|los santos|miami", True),
    ("cyberpunk", r"cyber\s?punk|neon city|blade\s?runner", True),
    ("synthwave", r"synth\s?wave|retro\s?wave|outrun|\b80s\b|eighties", True),
    ("anime", r"\banime\b|\bmanga\b", True),
    ("comic", r"comic(?: book)?|cartoon|pop art", True),
    ("horror", r"horror|spooky|scary|halloween|creepy", False),
    ("dreamy", r"dreamy|fairy\s?tale", False),
    ("space", r"outer space|\bspace\b|galaxy|cosmic", False),
]


def _blank(text: str, a: int, b: int) -> str:
    return text[:a] + " " * (b - a) + text[b:]


def parse_moves(p: str) -> tuple[list[dict], str]:
    """Timed camera moves in lower-case text p. Returns (moves, p with those words blanked out)."""
    moves: list[dict] = []
    out = p
    pos = 0
    q = p.replace("black and white", "black_and_white")  # same length, so positions still match p
    for clause in re.split(r"([,;!\n]|\.(?!\d)|\bthen\b|\band\b|\balso\b)", q):
        start, pos = pos, pos + len(clause)
        found, taken = [], []
        for kind, pat in MOVE_WORDS:
            for m in re.finditer(pat, clause):
                if re.match(r"\s*transitions?\b", clause[m.end():]):
                    continue
                if any(a < m.end() and m.start() < b for a, b in taken):
                    continue
                found.append((m.start(), m.end(), kind))
                taken.append((m.start(), m.end()))
        if not found:
            continue
        times = []
        for t in re.finditer(_TIME, clause):
            sec = int(t.group(1)) * 60 + int(t.group(2)) if t.group(1) else float(t.group(3))
            times.append((t.start(), t.end(), float(sec)))
        if not times:
            continue
        dur = re.search(_FOR, clause)
        found.sort()
        when = None
        for k, (a, b, kind) in enumerate(found):
            after = [t for t in times if t[0] >= b]
            t = (after[0] if after else times[-1])[2] if k >= len(times) else times[k][2]
            if when is not None and t <= when[0]:
                t = when[0] + when[1]      # "shake and zoom in at 5s": one after the other
            d = float(dur.group(1)) if dur else MOVES[kind]
            moves.append({"move": kind, "at": t, "duration": d})
            when = (t, d)
            out = _blank(out, start + a, start + b)
        for a, b, _ in times:
            out = _blank(out, start + a, start + b)
        if dur:
            out = _blank(out, start + dur.start(), start + dur.end())
    return moves, out


def simple_fields(prompt: str) -> dict:
    """Only the plan fields the text actually mentions (used for chat edits too)."""
    p = prompt.lower()
    plan: dict = {}

    # styles ("gta 6 style") and timed camera moves first, so their words aren't read as other things
    for style, pat, strong in STYLE_WORDS:
        m = re.search(pat, p)
        if m and (strong or re.search(r"style|background|backdrop|theme|world|scene|vibe|look", p)):
            plan["style"] = style
            p = _blank(p, m.start(), m.end())
            break
    if re.search(r"\bno style\b|remove (?:the )?style|normal style|plain style", p):
        plan["style"] = ""
        plan["background"] = "auto"
    if re.search(r"keep (?:the |my )?(?:original |real )?background|no (?:new |fake )?background|"
                 r"original background", p):
        plan["background"] = "keep"
    elif re.search(r"\b(?:in a|as a|on a) (?:card|frame)\b|\bframed\b|picture in picture", p):
        plan["background"] = "frame"
    elif re.search(r"(?:remove|replace|change|swap|new) (?:the |my )?background|background (?:replace|removal)", p):
        plan["background"] = "replace"
    moves, p = parse_moves(p)
    if moves:
        plan["moves"] = moves
    if re.search(r"no (?:camera )?moves|remove (?:the |all )?(?:camera )?moves", p):
        plan["moves"] = []
    # remove "at 12s" / "at 1:05" first, so those times aren't read as the video length
    p_dur = re.sub(r"(?:at|@|around)\s*(?:the\s*)?(?:\d{1,2}:\d{2}|\d{1,3}(?:\.\d)?)\s*(?:s|sec|secs|second|seconds)?\b"
                   r"(?:\s*mark)?", " ", p)

    if re.search(r"\b(16:9|youtube|landscape|horizontal)\b", p):
        plan["format"] = "youtube"
    elif re.search(r"\b(1:1|square)\b", p):
        plan["format"] = "square"
    elif re.search(r"\b(4:5|feed post|portrait post)\b", p):
        plan["format"] = "portrait"
    elif re.search(r"\b(9:16|reels?|tiktok|shorts|vertical|story)\b", p):
        plan["format"] = "reel"

    words = {"one": 1, "two": 2, "a": 1, "half a": 0.5}
    mins = re.search(r"\b(\d(?:\.\d+)?|one|two|a|half a)\s*(?:-|\s)?\s*(?:min|mins|minute|minutes)\b"
                     r"(?:\s*(?:and\s*)?(\d{1,2})\s*(?:s|sec|secs|second|seconds)\b)?", p_dur)
    m = re.search(r"\b(\d{1,3})\s*(?:-|\s)?\s*(s|sec|secs|second|seconds)\b", p_dur)
    if mins:
        n = mins.group(1)
        plan["duration"] = float(words.get(n, n) if n in words else n) * 60 + float(mins.group(2) or 0)
    elif m:
        plan["duration"] = float(m.group(1))

    looks = {
        "bleach_bypass": r"bleach[- ]?bypass",
        "teal_orange": r"teal (?:and|&) orange|orange (?:and|&) teal",
        "kodak": r"kodak|portra|ektar",
        "fuji": r"\bfuji",
        "orange_film": r"orange film|orange look",
        "high_contrast": r"high[- ]contrast|punchy contrast",
        "cool_blue": r"cool blue|blue grade|icy blue",
        "desaturated": r"desaturat|muted colou?rs|washed[- ]out",
        "vintage": r"vintage|old school|retro film",
        "cinematic": r"cinematic(?! blur)|movie look|cinematic lut",
        "film": r"\bfilm look|\bfilmic|analog",
        "golden": r"golden hour|golden",
        "pastel": r"pastel|soft colou?rs",
        "noir": r"\bnoir\b",
        "faded": r"faded|matte",
        "vivid": r"vivid",
        "warm": r"\bwarm\b|cozy|cosy|autumn|sunset",
        "cool": r"\bcool tones?\b|\bcool look\b|icy|winter|blue tones?",
        "moody": r"moody|dark|dramatic",
        "vibrant": r"vibrant|colorful|colourful|\bbright\b|\bpop\b(?!-)|punchy|summer",
        "bw": r"black and white|black & white|b&w|monochrome|grayscale|greyscale",
        "clean": r"clean|minimal|crisp|studio",
    }
    for look, pat in looks.items():
        if re.search(pat, p):
            plan["look"] = look
            break

    if re.search(r"upbeat|\bfast\b(?! transitions?)|energetic|\bquick\b(?! transitions?)|hype|snappy(?! transitions?)", p):
        plan["pace"] = "fast"
    elif re.search(r"\bslow\b|calm|relaxed|elegant|luxury|soft", p):
        plan["pace"] = "slow"

    if re.search(r"super[- ]?slow|ultra[- ]?slow", p):
        plan["speed"], plan["interpolate"] = 0.25, True
    elif re.search(r"slow[- ]?mo|slow motion", p):
        plan["speed"] = 0.5
    if re.search(r"smooth slow|optical flow|frame interpolation|interpolat", p):
        plan["interpolate"] = True
        plan.setdefault("speed", 0.5)
    if re.search(r"hyper ?lapse", p):
        plan["speed"] = 8.0
    elif re.search(r"time ?lapse", p):
        plan["speed"] = 6.0
    elif re.search(r"fast[- ]forward|speed up the (?:video|clips?)", p):
        plan["speed"] = 2.0
    if re.search(r"ramp(?:ing)? to slow|ramp into slow", p):
        plan["speed_ramp"] = "fast_slow"
    elif re.search(r"ramp(?:ing)? to fast|ramp(?:ing)? up", p):
        plan["speed_ramp"] = "slow_fast"
    elif re.search(r"speed[- ]?ramp(?:ing)?\b(?!\s+transition)|ramp(?:ed)? speed|velocity edit", p):
        plan["speed_ramp"] = "fast_slow_fast"
    if re.search(r"no speed ramp|remove (?:the )?(?:speed )?ramp", p):
        plan["speed_ramp"] = ""
    if plan.get("speed_ramp") and re.search(r"ramp(?:ing)? (?:to|into) slow", p) and plan.get("speed") == 0.5:
        del plan["speed"]                         # the ramp itself does the slow motion
    if re.search(r"hard cuts?|no transitions?|jump cuts?", p):
        plan["transition"] = "cut"
    elif re.search(r"slide|swipe", p):
        plan["transition"] = "slide"
    elif re.search(r"zoom transition", p):
        plan["transition"] = "zoom"

    m = re.search(r"([$₹€£])\s?(\d+(?:,\d{2,3})*(?:\.\d{1,2})?)", prompt) or \
        re.search(r"\b(rs\.?|inr|usd)\s?(\d+(?:,\d{2,3})*(?:\.\d{1,2})?)", prompt, re.I)
    if m:
        sym = {"rs": "₹", "rs.": "₹", "inr": "₹", "usd": "$"}.get(m.group(1).lower(), m.group(1))
        plan["price"] = f"{sym}{m.group(2)}"

    m = re.search(r"\btitle\s*[:=-]\s*([^,.\n]{2,40})", prompt, re.I) or \
        re.search(r"[\"“']([^\"”']{2,40})[\"”']", prompt)
    if m:
        plan["title"] = m.group(1).strip()

    m = re.search(r"(?:for (?:our|my|the) (?:new )?|launch(?:ing)? (?:our|my|the)? ?(?:new )?)"
                  r"([a-z0-9][a-z0-9 \-&']{1,30}?)(?=[,.!]| at | for | in | with |$)", p)
    if m:
        plan["product"] = m.group(1).strip().title()

    m = re.search(r"(@[a-z0-9_.]{2,30})", p)
    if m:
        plan["handle"] = m.group(1)

    for cta in ("shop now", "order now", "dm to order", "link in bio", "buy now", "visit us", "book now"):
        if cta in p:
            plan["cta"] = cta.title().replace("Dm", "DM")
            break

    m = re.search(r"#([0-9a-f]{6}|[0-9a-f]{3})\b", p)
    if m:
        plan["brand_color"] = "#" + m.group(1)
    else:
        m = re.search(r"\b(" + "|".join(COLOR_NAMES) + r")\b\s*(?:brand|colou?r|theme)", p)
        if m:
            plan["brand_color"] = COLOR_NAMES[m.group(1)]

    if re.search(r"\b4k\b|2160p?\b|ultra ?hd|\buhd\b", p):
        plan["resolution"] = "4k"
    elif re.search(r"\b1080p?\b|full ?hd", p):
        plan["resolution"] = "1080"
    if re.search(r"high(?:est)?[- ]quality|best quality|max(?:imum)? quality|\bhq\b|no quality loss|sharper video", p):
        plan["quality"] = "high"
    elif re.search(r"(?:standard|normal|fast) quality|quick render", p):
        plan["quality"] = "standard"
    if re.search(r"seamless loop|loop(?:ing|able)?(?: the)? video|make it loop|\bloop it\b|perfect loop", p):
        plan["loop"] = True
    if re.search(r"\bj[- ]cuts?\b", p):
        plan["audio_overlap"], plan["keep_audio"] = "j", True
    elif re.search(r"\bl[- ]cuts?\b", p):
        plan["audio_overlap"], plan["keep_audio"] = "l", True
    if re.search(r"no end ?card|no outro", p):
        plan["end_card"] = False

    if not plan.get("title") and plan.get("product"):
        plan["title"] = ("New: " + plan["product"]) if re.search(r"\bnew\b|launch", p) else plan["product"]

    # transitions: "spin transitions", "use flip", "mixed transitions", "spin at 15 sec"
    names = sorted(set(TRANSITIONS) | {"slide", "wipe", "whip", "cube", "zoom blur", "turn", "white flash",
                                       "dip to black", "crossfade", "push"}, key=len, reverse=True)
    found = []
    for name in names:
        pat = name.replace("_", "[ _-]?")
        for m in re.finditer(rf"\b{pat}\b", p):
            if not any(a <= m.start() < b for a, b, _ in found):
                found.append((m.start(), m.end(), name))
    found.sort()
    tr_found = [(a, b, n) for a, b, n in found
                if n not in ("cut", "zoom", "blur", "flash", "slice", "shake", "radial",
                             "light_leak", "rgb_split", "motion_blur", "speed_ramp")
                or re.search(rf"\b{n.replace('_', '[ _-]?')}\s+transitions?", p)]
    if re.search(r"mix(ed)?\s+transitions|different transitions|variety of transitions|all (kinds of )?transitions", p):
        plan["transition"] = "mixed"
    # a transition with a time in its own sentence/clause goes on that cut; one without is the default
    bounds = [0] + [m.end() for m in re.finditer(r"[,;!\n]|\.(?!\d)|\band\b|\bthen\b", p)] + [len(p)]
    time_re = r"(?:at|@|around)\s*(?:the\s*)?(\d{1,3}(?:\.\d)?)\s*(?:s|sec|secs|second|seconds)?\b"
    cuts, default = [], None
    for a, b, n in tr_found:
        lo = max(x for x in bounds if x <= a)
        hi = min(x for x in bounds if x > a)
        times = [(m.start(), float(m.group(1))) for m in re.finditer(time_re, p[lo:hi])]
        if times:
            after = [t for pos, t in times if lo + pos >= b]
            cuts.append({"at": after[0] if after else times[-1][1], "transition": n})
        elif default is None:
            default = n
    if cuts:
        plan["cut_transitions"] = cuts
    if default and "transition" not in plan:
        plan["transition"] = default
    if re.search(r"transitions? (?:of |at )?(\d(?:\.\d)?)\s*s", p):
        plan["transition_duration"] = float(re.search(r"transitions? (?:of |at )?(\d(?:\.\d)?)\s*s", p).group(1))
    elif re.search(r"(quick|fast|snappy) transitions?", p):
        plan["transition_duration"] = 0.3

    if re.search(r"\bbeats?\b|on beat|beat[- ]?sync|sync(ed)? to (the )?music|to the music", p):
        plan["beat_sync"] = True
    if re.search(r"smart cuts?|one take|single take|continuous|zoom cuts?|wide and close", p):
        plan["continuous"] = True
    if re.search(r"no smart cuts|montage of (the )?clips", p):
        plan["continuous"] = False
    if re.search(r"voice sync|lip[- ]?sync|keep (the |their |my )?voices?|audio sync|sound sync|in sync", p):
        plan["keep_audio"] = True

    effect_words = {
        "vignette": r"vignette", "grain": r"\bgrain|grainy|film grain", "letterbox": r"letterbox|black bars|cinema bars",
        "shake": r"camera shake|shaky effect|shake effect|handheld (?:look|feel|effect)", "retro": r"\bvhs\b|retro|glitchy look",
        "glow": r"\bglow(ing)? effect|dreamy|soft glow", "sharpen": r"sharpen|sharper",
        "pulse_on_beat": r"pulse|zoom on (the )?beat|bounce on (the )?beat",
        "flash_on_beat": r"flash on (the )?beat|beat flash|strobe",
        "light_leak": r"light[- ]?leaks?(?!\s+transition)", "film_burn": r"film burns?(?!\s+transition)",
        "lens_flare": r"lens flares?|\bflares?\b", "particles": r"particles|sparkles?|\bdust\b|glitter|floating lights",
        "bokeh": r"bokeh", "smoke": r"smoke|\bfog\b|\bmist\b|\bhaze\b",
        "chromatic": r"chromatic|aberration|colou?r fringe", "bloom": r"\bbloom",
        "fisheye": r"fish[- ]?eye", "lens_distortion": r"lens distortion|barrel distortion",
        "tilt_shift": r"tilt[- ]?shift|miniature", "cinematic_blur": r"cinematic blur|blurr?ed edges|soft edges",
        "double_exposure": r"double exposure", "ghosting": r"\bghost(?:ing|ly)?\b",
        "motion_blur": r"motion blur(?!\s+transition)",
    }
    fx = [e for e, pat in effect_words.items() if re.search(pat, p)]
    if fx:
        plan["effects"] = fx
    if re.search(r"no effects|remove (the |all )?effects", p):
        plan["effects"] = []

    if re.search(r"blur(red)? (background|bg)|don'?t crop|no crop|fit (the )?whole|show the whole", p):
        plan["fit"] = "blur"
    if re.search(r"original (sound|audio)|keep (the )?(sound|audio)|with sound|clip audio", p):
        plan["keep_audio"] = True
    if re.search(r"mute|no (original )?sound|remove (the )?(clip )?audio", p):
        plan["keep_audio"] = False

    for word, key, val in (("brighter", "brightness", 0.35), ("darker", "brightness", -0.35),
                           ("more contrast", "contrast", 0.4), ("less contrast", "contrast", -0.3),
                           ("more saturated", "saturation", 0.4), ("more colou?r", "saturation", 0.4),
                           ("less saturated", "saturation", -0.4), ("warmer", "warmth", 0.5),
                           ("cooler", "warmth", -0.5)):
        if re.search(rf"\b{word}\b", p):
            plan[key] = val

    for style, pat in (("outline", r"outlined?|stroke"), ("box", r"boxed|text box|box(ed)? text|label"),
                       ("neon", r"\bneon\b"), ("shadow", r"shadow text|drop shadow")):
        if re.search(pat, p):
            plan["text_style"] = style
            break
    for anim, pat in (("words", r"word[- ]by[- ]word|pop[- ]?in words|tiktok captions"),
                      ("typewriter", r"typewriter|typing (effect|text)"),
                      ("slide", r"slide[- ]in text|text slides?|sliding text")):
        if re.search(pat, p):
            plan["text_animation"] = anim
            break
    m = re.search(r"(?:text|captions?) (?:at|on) (?:the )?(top|bottom|center|middle)", p)
    if m:
        plan["caption_position"] = "center" if m.group(1) == "middle" else m.group(1)

    if plan.get("style"):
        for k, v in style_defaults(plan["style"]).items():
            plan.setdefault(k, v)
    # match a reference video ("match the reference", "same style as the reference", "its music")
    ref_words = r"(?:reference|ref video|ref clip|sample video|example video)"
    if re.search(rf"\b(?:don'?t|do not|stop|no longer|without)\b[^,.]*\b(?:match|{ref_words[3:-1]})", p) \
            or re.search(r"\bno reference\b|\bignore the reference\b", p):
        plan["match"] = []
    elif re.search(rf"\b(?:match|matching|copy|like|same (?:style|edit|vibe|feel|look) as|in the style of|based on|"
                   rf"follow)\b[^.]*\b{ref_words}\b|\b{ref_words}\b[^.]*\b(?:match|copy|same)\b", p):
        only = []
        if re.search(r"\b(?:colou?rs?|grade|grading|tones?)\b", p):
            only.append("color")
        if re.search(r"\b(?:cuts?|cutting|rhythm|pacing|timing|edit points)\b", p):
            only.append("cuts")
        if re.search(r"\b(?:length|duration|as long as)\b", p):
            only.append("length")
        if re.search(r"\b(?:mood|grain|letterbox|bars|vignette)\b", p):
            only.append("mood")
        everything = not only or re.search(r"\b(?:everything|all of it|exactly|whole|entire|style|edit)\b", p)
        plan["match"] = (["color", "cuts", "length", "mood"] if everything else only)
    if plan.get("match") is not None or re.search(rf"\b{ref_words}\b", p):
        if re.search(r"\b(?:its|their|same|reference'?s?|ref'?s?|that|original)\s+(?:music|song|audio|sound|track)\b|"
                     r"\b(?:music|song|audio|sound|track) (?:from|of) the (?:reference|ref)\b", p):
            plan["match"] = list(dict.fromkeys(plan.get("match") or ["color", "cuts", "length", "mood"])) + ["music"]
    return plan


# ---------------------------------------------------------------- Claude mode
_TRANSITION_ENUM = {"type": "string", "enum": list(TRANSITIONS)}
PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "format": {"type": "string", "enum": list(FORMATS)},
        "duration": {"type": "number", "description": "Montage length in seconds, 5-120 (2 minutes max). Reels default 15."},
        "look": {"type": "string", "enum": list(LOOKS), "description": "Color filter."},
        "transition": {**_TRANSITION_ENUM, "description":
                       "Default transition for every cut. 'mixed' varies them (slide, zoom, whip, flash, spin...). "
                       "'cut' = hard cut."},
        "transition_duration": {"type": "number", "description": "Seconds per transition, 0.2-1.2 (default 0.5)."},
        "cut_transitions": {"type": "array", "description":
                            "Override single cuts. Use 'cut' (number from the cut list in the state) or 'at' "
                            "(seconds; the nearest cut is used).",
                            "items": {"type": "object", "properties": {
                                "cut": {"type": "integer"}, "at": {"type": "number"}, "transition": _TRANSITION_ENUM},
                                "required": ["transition"]}},
        "pace": {"type": "string", "enum": list(PACES)},
        "speed": {"type": "number", "description": "Speed for all video clips: 1 normal, 0.5 slow motion, 0.25 super slow (with interpolate), 2 fast forward, 6 timelapse, 8 hyperlapse (max 10)."},
        "speed_ramp": {"type": "string", "enum": ["", "fast_slow_fast", "fast_slow", "slow_fast"], "description":
                       "Speed ramp inside every video clip: fast_slow_fast (classic ramp), fast_slow (ramp to slow "
                       "motion), slow_fast (ramp to fast). '' = off."},
        "ramp_files": {"type": "object", "additionalProperties": {"type": "string",
                       "enum": ["fast_slow_fast", "fast_slow", "slow_fast"]},
                       "description": "Speed ramp for single clips, e.g. {\"44.mov\": \"fast_slow\"}."},
        "interpolate": {"type": "boolean", "description":
                        "Smooth (optical-flow) slow motion: makes in-between frames. Much slower to render."},
        "beat_sync": {"type": "boolean", "description": "Land every cut on the music's beat. Needs a music file."},
        "continuous": {"type": ["boolean", "null"], "description":
                       "Smart cuts: one clip plays in real time and cuts switch between wide / medium / "
                       "close-up framing on the beat, so its own voice and music stay in sync. Automatic "
                       "when there's exactly one video (null). true forces it with more files; false turns it off."},
        "brightness": {"type": "number", "description": "-1..1, 0 = unchanged."},
        "contrast": {"type": "number", "description": "-1..1, 0 = unchanged."},
        "saturation": {"type": "number", "description": "-1..1, 0 = unchanged."},
        "warmth": {"type": "number", "description": "-1 (cooler) .. 1 (warmer), 0 = unchanged."},
        "effects": {"type": "array", "items": {"type": "string", "enum": list(EFFECTS)},
                    "description": "Full list of effects to apply (send the whole list; [] removes all). "
                                   "*_on_beat effects need music."},
        "moves": {"type": "array", "description":
                  "Camera moves at a moment (send the complete list; [] removes all). 'Shake the video at 12 "
                  "seconds' -> {move: shake, at: 12}. tilt = tilt_right. Default durations: shake 0.8, tilt 1.2, "
                  "swing 1.4, zoom_in 1.2 (zooms in, holds, eases back), zoom_out 1.0, punch 0.4 (snap/crash zoom), "
                  "spin 0.8, flash 0.35, blur 0.8, glitch 0.5, bw 1.5, pan_left/pan_right 2 (also truck), "
                  "tilt_up/tilt_down 2 (camera tilt, also pedestal; plain 'tilt' = tilt_right rotation), "
                  "crane_up/crane_down 2.5, dolly_in 3 (slow push), dolly_out 2.5, rotate_180 1.5, reveal 1.2 "
                  "(fade + zoom out), vertigo 2.5 (dolly zoom), freeze 1 (freeze frame), stutter 1, trail 1.5 "
                  "(motion trail / frame blending). strength 0.2-2.5 (1 = normal).",
                  "items": {"type": "object", "properties": {
                      "move": {"type": "string", "enum": list(MOVES)}, "at": {"type": "number"},
                      "duration": {"type": "number"}, "strength": {"type": "number"}},
                      "required": ["move", "at"]}},
        "style": {"type": "string", "enum": [""] + list(STYLES), "description":
                  "Themed world behind the subject of the raw footage: " +
                  "; ".join(f"{k} = {v['label']}" for k, v in STYLES.items()) +
                  ". 'GTA 6 style' / 'GTA' -> sunset_city. Also sets a matching look, effects, text style and "
                  "transition unless the user chose those. '' removes the style."},
        "background": {"type": "string", "enum": list(BACKGROUNDS), "description":
                       "auto = replace when a style is set. replace = cut out the people/product and put the "
                       "style's scene behind them; frame = the whole shot on a rounded card over the scene; "
                       "keep = original background (style only changes the look)."},
        "fit": {"type": "string", "enum": ["crop", "blur"],
                "description": "crop = fill the frame; blur = show the whole shot over a blurred copy."},
        "clip_speeds": {"type": "object", "additionalProperties": {"type": "number"},
                        "description": "Per-file speed, e.g. {\"02_pour.mp4\": 0.5}."},
        "reverse_files": {"type": "array", "items": {"type": "string"}, "description": "Video files to play backwards."},
        "mirror_files": {"type": "array", "items": {"type": "string"}, "description": "Files to flip horizontally."},
        "audio_overlap": {"type": "string", "enum": ["", "j", "l"], "description":
                          "J-cut (next clip's sound starts before the picture) or L-cut (sound runs on after the "
                          "cut). Needs keep_audio."},
        "loop": {"type": "boolean", "description": "Seamless loop: the end blends into the start (no end card)."},
        "match": {"type": "array", "items": {"type": "string",
                                             "enum": ["color", "cuts", "length", "mood", "music"]},
                  "description": "Match the reference video: color (grade), cuts (where it cuts, its rhythm), "
                                 "length, mood (letterbox, grain, vignette, black and white), music (use its "
                                 "soundtrack; only when asked). 'Match the reference' = color, cuts, length, mood. "
                                 "[] turns matching off."},
        "reference": {"type": "string", "description": "Which uploaded file is the reference, when the user names "
                                                       "one (it is then left out of the footage). Empty = the file "
                                                       "named reference.* / ref.*."},
        "keep_audio": {"type": "boolean", "description": "Keep the clips' own sound (music is turned down under it)."},
        "music_volume": {"type": "number", "description": "0..1, default 0.8."},
        "title": {"type": "string", "description": "Short hook over the first shot, max ~5 words."},
        "product": {"type": "string"},
        "price": {"type": "string", "description": "With currency symbol, exactly as the user gave it. Empty if not given."},
        "cta": {"type": "string", "description": "2-3 word call to action."},
        "handle": {"type": "string"},
        "captions": {"type": "array", "items": {"type": "string"},
                     "description": "0-4 very short overlay lines (max ~5 words each), spread over the middle shots."},
        "texts": {"type": "array", "description": "Text at exact times, e.g. a 'Sale ends Sunday' at 10 s.",
                  "items": {"type": "object", "properties": {
                      "text": {"type": "string"}, "at": {"type": "number"}, "duration": {"type": "number"},
                      "position": {"type": "string", "enum": list(POSITIONS)}}, "required": ["text", "at"]}},
        "text_style": {"type": "string", "enum": list(TEXT_STYLES)},
        "text_animation": {"type": "string", "enum": list(TEXT_ANIMATIONS),
                           "description": "words = word-by-word pop-in, typewriter = letter by letter."},
        "caption_position": {"type": "string", "enum": list(POSITIONS)},
        "brand_color": {"type": "string", "description": "Hex like #1B2A49."},
        "text_color": {"type": "string", "description": "Hex with good contrast on brand_color."},
        "end_card": {"type": "boolean"},
        "quality": {"type": "string", "enum": ["standard", "high"], "description":
                    "high = sharper output with less quality loss (slower render, bigger file). Only when asked."},
        "resolution": {"type": "string", "enum": ["1080", "4k"], "description":
                       "4k = 2160x3840 for a reel (always high quality; much slower, big file). Only when asked."},
        "drop_blurry": {"type": "boolean"},
    },
    "required": ["format", "duration", "look", "transition", "pace", "title", "cta", "brand_color", "text_color"],
}

SYSTEM = """You are the planning step of a video editor that makes short product videos \
for small retail shops (Instagram Reels, TikTok, Shorts). Read the shop owner's description \
and the list of media files, then call make_plan with the edit plan.

Rules:
- Never invent a price, discount, handle or product claim the user didn't give. Leave it empty.
- Titles and captions are punchy and short. No hashtags, no emojis unless the user used them.
- Default to a 15 second 9:16 reel unless the user says otherwise.
- Choose the look and pace that match the mood they describe.
- Only turn on extras the user asks for (effects, sharpen, blur-fill, keep_audio, beat_sync, \
drawn transitions like spin/flip/whip/glitch, words/typewriter text). Otherwise: fades, fade \
text, no effects. Extras make rendering slower.
- Camera moves at a time ("shake at 12 s", "tilt at 5 s", "zoom in at 8 s") go in moves.
- A style or world ("GTA 6 style", "cyberpunk", "anime") goes in style; it puts that scene behind \
the subject of the footage."""


def claude_plan(prompt: str, media_names: list[str] | None = None, client=None) -> EditPlan:
    if client is None:
        import anthropic
        client = anthropic.Anthropic()
    files = "\n".join(f"- {n}" for n in (media_names or [])) or "(not listed)"
    msg = client.messages.create(
        model=MODEL,
        max_tokens=1500,
        system=SYSTEM,
        tools=[{"name": "make_plan", "description": "Submit the edit plan.", "input_schema": PLAN_SCHEMA}],
        tool_choice={"type": "tool", "name": "make_plan"},
        messages=[{"role": "user", "content": f"Description:\n{prompt}\n\nMedia files:\n{files}"}],
    )
    for block in msg.content:
        if getattr(block, "type", None) == "tool_use":
            data = block.input if isinstance(block.input, dict) else json.loads(block.input)
            return EditPlan.from_dict(with_style_defaults(data))
    raise RuntimeError("Claude did not return an edit plan")


def with_style_defaults(changes: dict, current: dict | None = None) -> dict:
    """When the style changes, fill in its look/effects/text/transition unless they were given too."""
    style = changes.get("style")
    if not style or (current or {}).get("style") == style:
        return changes
    out = dict(changes)
    for k, v in style_defaults(style).items():
        if k == "effects":
            out["effects"] = list(dict.fromkeys((out.get("effects") or (current or {}).get("effects") or []) + v))
        else:
            out.setdefault(k, v)
    return out


def make_plan(prompt: str, media_names: list[str] | None = None, mode: str | None = None) -> tuple[EditPlan, str]:
    mode = (mode or os.environ.get("REEL_AGENT_MODE") or "").lower()
    if not mode:
        mode = "claude" if os.environ.get("ANTHROPIC_API_KEY") else "simple"
    if mode == "claude":
        return claude_plan(prompt, media_names), "claude"
    return simple_plan(prompt), "simple"
