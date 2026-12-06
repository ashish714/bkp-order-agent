# Reel Agent

Turn a folder of raw phone photos and clips, plus one sentence, into an edited
product Reel for a small shop.

```bash
reel-agent ./candle "15 sec warm reel for our new soy candle, \$24, shop now, @glowco, brown brand color"
```

Sample output: [`examples/sample-reel.mp4`](examples/sample-reel.mp4) · All features (spin, flip, whip, cube, glitch, zoom on the beat): [`examples/sample-features.mp4`](examples/sample-features.mp4) · Chat page: [`examples/chat-screens.png`](examples/chat-screens.png)

What you get: a 9:16 MP4 with the best shots in order, slow zooms on photos, the
sharpest part of each clip, a color look, transitions, an opening title, a price
tag, short captions, music and a branded end card ("Soy Candle · $24 · SHOP NOW · @glowco").

## What it does

The main CapCut editing tools, driven by a sentence instead of a timeline.

**Editing**
- **Smart cuts from one clip** (dance, talking, performance): upload a single video and it plays in real
  time for the full length, while cuts on the beat switch between wide, medium and close-up framing centred
  on the people moving. The clip's own sound runs unbroken, so voices and music stay in sync.
- **Several pieces per clip:** with few files and a longer video, long clips are cut into several pieces
  (in time order) instead of one.
- **Edits from one sentence**, then takes changes in chat ("shorter", "spin at 15 sec", "add grain").
- **Picks the shots:** files go in filename order, clearly blurry shots are dropped, and each clip's sharpest part is used.
- **Photos come alive** with slow zooms and pans (Ken Burns).
- **Speed:** slow motion or fast for the whole video or one clip. **Reverse** and **mirror** any clip.
- **Canvas:** 9:16, 1:1, 4:5, 16:9. **Blur-fill** shows the whole shot over a blurred copy instead of cropping.

**Transitions (45+)**
- Basic: fade, dissolve, flash (white), fade to black, grayscale fade.
- Movement: slide, push, wipe, cover and reveal, in any direction; doors, diagonal, squeeze, slice, wind.
- Camera: zoom, circle open/close, radial, pixelize, blur.
- CapCut-style (drawn frame by frame): **spin**, **3D flip**, **cube**, **zoom in/out blur**, **whip pan**, **glitch**, **shake**,
  **light leak**, **RGB split**, **motion blur**, **speed ramp**, **smash cut** (hard cut with a flash).
- One style for every cut, `mixed` for variety, or a **different transition per cut** ("glitch at 8 s, spin at 15 s").
- **Beat sync:** finds the beat in your music and lands every cut on it.

**Look**
- **Filters:** natural, warm, cool, moody, vibrant, clean, black & white, vintage, film, cinematic, golden, pastel, noir,
  faded, vivid, teal & orange, bleach bypass, high contrast, orange film, Kodak-style, Fuji-style (my own
  approximations of those film looks, not official presets), cool blue, desaturated.
- **Adjust:** brightness, contrast, saturation, warmth.
- **Effects:** vignette, film grain, letterbox bars, camera shake, retro/VHS, glow, sharpen, **zoom pulse on the beat**, **flash on the beat**.
- **Light overlays:** light leaks, film burn, lens flare, particles / dust, bokeh, smoke / fog (drawn loops,
  screen-blended over the video).
- **Lens and blend effects:** chromatic aberration, bloom, fisheye, lens distortion, tilt-shift (miniature),
  cinematic blur (soft edges), double exposure (the video over a later moment of itself), ghosting, motion blur.
- **Seamless loop:** the end blends back into the start. **J-cut / L-cut:** with the clips' own sound, the next
  clip's sound starts early (J) or the last clip's sound runs on (L).

**Camera moves at a moment** ("shake the video at 12 seconds", "tilt at 5 s", "zoom in at 8 s for 2 seconds")
- **shake** (handheld), **tilt** left/right (dutch angle), **swing**, **zoom in** (and hold), **zoom out**,
  **punch** (snap / crash zoom), **spin** 360°, **rotate 180**, **flash**, **blur**, **glitch**, **black & white**.
- **pan** left/right (truck), **tilt up/down** (pedestal), **crane** up/down, **dolly in/out** (push in / pull out),
  **reveal** (fade in while zooming out), **dolly zoom** (vertigo: the background zooms while the subject keeps
  its size; needs the cut-out model, otherwise a push-in), **freeze frame**, **stutter**, **motion trail**.
- Times like `12s`, `12 seconds` or `0:12`; optional `for 2 seconds`.
- These are made by moving inside the frame you filmed. Real tracking, orbit, crane or drone shots, and shot
  angles (low angle, bird's-eye, POV...) have to be filmed that way.

**Speed**
- **Slow motion**, **super slow motion** (smooth: in-between frames are made with optical flow, slow to render),
  **fast forward**, **timelapse** (6x), **hyperlapse** (8x), up to 10x.
- **Speed ramps**: "speed ramp" (fast → slow → fast in every clip), "ramp to slow motion", "ramp to fast", or for one
  clip ("speed ramp 44"). Ramped clips drop their own sound.
- Follow-ups add to them ("also tilt at 9s"); "remove the shake" takes one out. Text stays steady on top.

**Styles: put the footage in a themed world** ("GTA 6 style", "cyberpunk", "anime style")
- The people / product in your raw footage are cut out and placed in front of a drawn scene that slowly drifts:
  **sunset city** (GTA-style: sunset, palms, skyline over the water; say "GTA", "GTA 6" or "Vice City"),
  **cyberpunk** neon city, **synthwave** (80s), **anime** sky, **comic** book, **horror** night, **dreamy** pastel, **outer space**.
- A style also brings a matching color grade, effects, text style and transition, unless you pick your own.
- "keep the original background" keeps the real background and only changes the look; "in a card" shows the whole
  shot on a rounded card over the scene. Shots with no clear subject (e.g. a landscape) automatically use the card.
- Cutting out uses a small model (U2-Net, 4.5 MB, downloaded once to `~/.reel-agent/models`) run with
  `onnxruntime` (`pip install -e ".[bg]"`). Without it, shots go on the card. The scenes are original drawings,
  not game art.

**Quality**
- Say **"high quality"** for less quality loss: in-between clips are kept near-lossless, so the footage is only
  really compressed once, at the end, with a slower, sharper setting. Renders take longer and files are bigger.
- Say **"4k"** for 2160×3840 output (3840×2160 for 16:9). Always high quality. Much slower (several times
  a 1080p render) and the files are large; best with 4K source footage.
- Instagram, WhatsApp and TikTok compress videos again when you upload them.

**Text**
- Opening title, captions, and text at exact times ("Sale ends Sunday" at 10 s).
- **Styles:** shadow, outline, box, neon. **Animations:** fade, slide in, word-by-word, typewriter. Top, center or bottom.
- Price tag in your brand color, plus an end card with product, price, CTA button, logo and @handle
  (only when there's a product, price or handle to show).

**Audio**
- Your music track, fitted and faded. **Keep the clips' own sound** (music turns down under it). Music volume.

**Match a reference video**
- Upload a video named **reference.mp4** (or `ref.mov`, `reference_2.mp4` …) next to your clips and say
  **"match the reference"**. Or point at an uploaded file: "use 44v as the reference". The reference is
  never used as footage.
- It measures the reference and copies:
  - **color**: brightness, contrast, saturation and tint (your shots are graded towards it)
  - **cuts**: where it cuts, so the fast and slow parts of the edit follow it (stretched if your video is a different length)
  - **length**: its duration (up to 2 minutes)
  - **mood**: letterbox bars, film grain, vignette, black and white
  - **music**: its own soundtrack, only when you ask ("with its music"). With the same song and the same
    length, your cuts land where the reference's do.
- Ask for just some parts: "match only the colours of the reference", "copy the cuts from the reference".
  Anything you say yourself wins ("match the reference but make it 60 sec", "… with a warm look").
  "Don't match the reference" turns it off.
- Not copied: its exact effects, text, fonts and camera moves (ask for the closest ones by name), or
  slow motion. With a single clip (smart cuts) only color, length and mood are matched.
- CLI: `--reference ref.mp4 [--match color,cuts,length,mood,music]`.

**Not possible:** AI-generated footage, removing single objects, voiceover, auto-captions from speech, stickers/emoji, stabilizing shaky footage, keyframing one moment.

Extras that cost render time (effects, drawn transitions, word-by-word text, clip sound, beat sync, styled
backgrounds, which are the slowest) are only
used when you ask for them. Each render prints `[reel] using: …` in the Terminal. Quitting the app with
Ctrl+C also stops any render in progress.

## Chat version (easiest)

A web page where you drag in photos and clips, describe the video, watch it, and keep
chatting to change it.

```bash
pip install -e ".[ai,heic,web,bg]"
export ANTHROPIC_API_KEY=sk-ant-...     # optional; without it you get simple (keyword) mode
reel-agent-web
```

Open **http://localhost:8000**, then:

1. Tap **＋ Add photos / videos**, or drag files in. Add an `.mp3` for music, and name your logo `logo.png` to put it on the end card.
2. Type what you want: *"15 sec Reel for our new soy candle, $24, cozy autumn vibe, @glowco"*.
3. Watch the video in the chat. Ask for changes: *"make it shorter"*, *"price is $19 now"*,
   *"drop the shaky clip"*, *"moody look"*, *"put the close-up first"*. Each change re-renders the video (usually under a minute).
4. Tap **Download** for the final MP4. Thumbnails that are dimmed weren't used.

In **AI mode** (API key set), Claude understands normal conversation, edits only what you ask
for, and can reorder or drop files by name. It costs about 2–3 cents per message.
In **simple mode** (no key), each message is read for keywords ("shorter", "warm", "$19",
"square", "remove 02_pour") and merged into the current video.

To open it on your phone over the same Wi-Fi, run `HOST=0.0.0.0 reel-agent-web` and go to
`http://<your-laptop-ip>:8000`. Anyone on that network can then reach it, so only do this on your home Wi-Fi.

While a video renders, the Terminal shows progress lines like `[reel] shot 3/9 …` and `[reel] final pass …`.
A typical Reel takes 1–3 minutes; many 4K clips plus drawn transitions and effects take longer.

Uploads and renders are saved in `~/.reel-agent/sessions/` (change it with `REEL_AGENT_DATA`).
Files up to **5 GB each** can be uploaded (change it with `REEL_AGENT_MAX_UPLOAD_MB`). They're written straight to
disk as they arrive, with a progress bar, so big 4K videos don't fill your computer's memory. The app checks there's
enough free disk space first.

## Two modes

| | Simple mode (default) | AI mode |
|---|---|---|
| Needs an API key | No | Yes, `ANTHROPIC_API_KEY` |
| Understands | Keywords: "warm", "15 sec", "$24", "square", "hard cuts", "@handle", "navy brand color" | Loose descriptions: "cozy autumn vibe for the candle, keep it short". Also writes the title and captions |

It uses AI mode when `ANTHROPIC_API_KEY` is set. Force a mode with `--mode simple|claude`.

## Setup

You need Python 3.10+ and ffmpeg.

```bash
# Mac
brew install ffmpeg
# Windows
winget install ffmpeg

cd reel-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[ai,heic,bg,dev]"  # ai = Claude mode, heic = iPhone photos, bg = style backgrounds
```

## Usage

```bash
reel-agent <folder> "<description>" [options]

  -o, --out FILE        output file (default: <folder>/reel.mp4)
  --music FILE          background music (mp3 / m4a / wav)
  --logo FILE           logo for the end card (transparent PNG works best)
  --font FILE           your brand font (.ttf / .otf)
  --brand-color HEX     override the brand color, e.g. '#1B2A49'
  --keep-all            don't drop blurry shots
  --reference FILE      match this video's color, cuts, length and mood
  --match LIST          what to match: color,cuts,length,mood,music
  --dry-run             show the plan and shot list without rendering
  --save-plan FILE      save the plan as JSON...
  --plan FILE           ...edit it by hand, then render from it
```

Examples:

```bash
reel-agent ./drop "square post, vibrant, fast, Rs 1499, DM to order, @lorven.interio"
reel-agent ./shoot "youtube, moody, slow motion, 30 seconds" --music track.mp3
reel-agent ./candle "cozy autumn vibe, short" --mode claude --save-plan plan.json --dry-run
reel-agent ./dance "gta 6 style, shake the video at 12 seconds, tilt at 5s, zoom in at 8s"
```

A plan file looks like this (every field is optional):

```json
{
  "format": "reel", "duration": 14, "look": "warm", "transition": "slide", "pace": "medium",
  "title": "Autumn glow", "product": "Soy Candle", "price": "$24", "cta": "Shop now",
  "handle": "@glowco", "captions": ["Hand-poured", "Clean 40-hour burn"],
  "brand_color": "#6D4C41", "text_color": "#FFFFFF", "end_card": true,
  "moves": [{"move": "shake", "at": 12, "duration": 0.8}, {"move": "tilt_left", "at": 5}],
  "style": "sunset_city", "background": "auto"
}
```

`duration` is the length of the montage: 5 to 120 seconds (2 minutes max; say "2 min", "1 min 30 sec" or "90s"). The video can only be as long as your footage allows. The end card adds about 2 seconds.

## How it works

```
folder + description
   │
   ├─ planner.py   simple_plan() keywords  ─┐
   │               claude_plan() Claude    ─┴─► EditPlan (plan.py)
   │
   ├─ media.py     find files → score sharpness → drop blurry → choose shots and lengths
   ├─ chat.py      ReelChat: one Claude call per message, edit_video tool → re-render
   ├─ web/         FastAPI server + single-page chat (upload, video, download)
   ├─ smartcut.py  one clip in real time: motion-tracked wide/medium/close framing cut on the beat
   ├─ procs.py     tracks ffmpeg processes so quitting the app stops them
   ├─ beats.py     beat detection (numpy) → cut times snapped to beats
   ├─ transitions.py  spin / flip / cube / whip / zoom / glitch / shake drawn with Pillow
   ├─ effects.py   filters, adjustments, effects, timed camera moves (ffmpeg filter strings)
   ├─ backgrounds.py  style scenes (Pillow) + subject cut-out (U2-Net, onnxruntime) composited per shot
   ├─ reference.py  measure a reference video (cuts, YUV colour stats, bars, grain) and match it
   ├─ overlays.py  draw title / price tag / captions / end card as PNGs (Pillow)
   └─ render.py    ffmpeg: one clip per shot (zoom/pan, look) → xfade chain
                   → overlays → music → MP4 (H.264 + AAC, faststart)
```

Claude mode asks `claude-opus-5-5` to fill in the plan through a forced tool call,
so the output is always valid JSON. It's told never to invent a price or claim
you didn't give.

## Tests

```bash
pytest
```

The tests generate their own photos and clips with ffmpeg and render real videos
(about 90 seconds). Claude mode is tested with a fake client, so no key is needed.

## Ideas for next

- Auto captions from speech with Whisper
- Host the chat page so shop owners can use it from their phones (needs login and storage)
- Saved brand kits per shop (colors, font, logo, handle)
