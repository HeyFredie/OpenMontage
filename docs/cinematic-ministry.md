# The cinematic_ministry Visual Preset (Checkpoint A)

A reusable cinematic look for ministry videos: restrained warm-gold
accents on a deep, calm palette with serif display typography. Everything
here runs locally — no paid services, no downloads, no font fetching.

## Turning it on

Put one line in your project's `visual_settings.json`:

```json
{ "visual_preset": "cinematic_ministry" }
```

That alone restyles a normal project: the color palette, typography, and
motion pacing change everywhere, and your existing title/text scenes are
automatically presented as cinematic cards. Projects that don't select a
preset look exactly as they did before.

## How your scenes become cards

Existing scenes are mapped automatically, in this order, and no scene is
ever counted twice or retimed:

1. Scenes you explicitly mark `ministry_title`, `ministry_section`,
   `ministry_scripture`, or `ministry_closing` stay as marked.
2. A scene with a `reference` (e.g. "Hebrews 11:1") becomes a
   **scripture card** — verse large and readable, reference in gold.
3. An `end_tag` scene becomes the **closing card**.
4. Of the remaining title/text scenes: the first becomes the **title
   card**, the last becomes the **closing card** (only if none exists
   yet), and the ones in between become **section cards**.
5. A single title/text scene becomes the title card only.

Charts, video clips, terminal demos, and images keep their type and simply
receive the new palette.

## Every setting and its default

| Setting | Default | Notes |
|---|---|---|
| `visual_preset` | *(none)* | Set to `cinematic_ministry` to activate |
| `primary_color` | `#152238` | Deep navy |
| `accent_color` | `#C9A227` | Restrained warm gold |
| `heading_font` | Georgia/Palatino serif stack | Local fonts only |
| `body_font` | Segoe UI system stack | Local fonts only |
| `transition_style` | `fade_through_background` | Or `soft_rise` |
| `transition_duration` | `0.6` | Seconds, allowed 0.2–1.5 |
| `ministry_name` | *(empty)* | Shown on title/closing when set |
| `ministry_logo` | *(empty)* | Optional image path; never required |
| `logo_placement` | `all` | `intro`, `closing`, `corner`, `intro_closing`, `all`, `none` |
| `title_primary` / `title_secondary` | *(empty)* | Fallback title text |
| `closing_primary` / `closing_secondary` | *(empty)* | Fallback closing text |

Example with overrides:

```json
{
  "visual_preset": "cinematic_ministry",
  "ministry_name": "Be Still & Know Ministries",
  "ministry_logo": "assets/logo.png",
  "logo_placement": "corner",
  "transition_style": "soft_rise"
}
```

## Transitions

Both transitions animate each scene inside its own time slot, so narration
timing, caption timing, and total video length never change:

- **fade_through_background** (default) — each scene fades in from and
  out to the shared background.
- **soft_rise** — the same fade with a gentle upward settle.

A single scene can override the style with `"transition_style"` on that
scene.

## Branding (all optional)

With a logo configured, `logo_placement` controls an intro-card logo, a
closing-card logo, and/or a subtle persistent corner mark (top-right,
inside the safe margin, aspect preserved, restrained opacity). No logo, no
problem — every card renders normally without one.

## Motion and atmosphere (Phase 3B1)

With the preset on, your local photos and stills gently move instead of
sitting frozen, a soft warm light warms the frame, and a few faint golden
particles drift upward. All of it is restrained by default, needs no
configuration, and runs entirely on this computer.

| Setting | Default | Notes |
|---|---|---|
| `still_motion_direction` | `in` | Also `out`, `left`, `right`, `up`, `down` |
| `still_motion_intensity` | `0.12` | 0–1; `0` turns still motion off |
| `warm_light_intensity` | `0.18` | 0–1; `0` turns the warm light off |
| `particle_intensity` | `0.15` | 0–1; `0` turns particles off |
| `particle_seed` | `7` | See below |
| `lower_third_name` | *(empty)* | Person's name; empty = no lower third |
| `lower_third_role` | *(empty)* | Role/title line under the name |
| `lower_third_enabled` | `true` | Set `false` to suppress even with a name |
| `lower_third_position` | `left` | Or `center` |

A single scene can override the motion direction with
`"motion_direction"` on that scene. Motion is computed from the scene's
own clock — it never freezes early, never shows past the photo's edges,
and never changes scene timing or video length.

**About the particle seed:** the particles are "random-looking" but
completely repeatable. The seed is the recipe number — render the same
project twice and every particle lands in exactly the same place; change
the seed and you get a different (equally subtle) arrangement.

**Lower thirds:** set a name (and optionally a role) and a branded lower
third slides in near the start of the video, holds, and slides out. It
automatically sits **above** the caption area: the exact caption space is
calculated from your own Phase 2 caption settings (font size, lines,
margins, safe-area override included), so captions and the lower third
can never overlap. In a video without captions, the lower third simply
uses its normal position near the bottom.

## Backgrounds today and tomorrow

Scene backgrounds currently come from still images already on your
computer (free, offline) via a small internal seam
(`lib/scene_background.py`). Future sources — local video, stock or
generated imagery — will plug into that same seam, and any paid source
must present a cost estimate, a declared maximum cost, and pass the daily
budget gate before it can deliver anything. None of that exists yet.

## Background music with narration ducking (Phase 3B2)

Point your project at a music file already on this computer and it is
mixed under the video automatically — looped if it's shorter than the
video, trimmed if longer, faded in and out, and **ducked** (turned down)
whenever the narrator speaks, recovering smoothly afterward. The
narration itself is never touched: it passes to the final mix with no
volume change, no compression, and no normalization.

Settings live in `music_settings.json` in your project folder:

| Setting | Default | Bounds | Notes |
|---|---|---|---|
| `music_path` | *(empty)* | local file only | Empty = no music; URLs rejected |
| `music_gain_db` | `-10` | −40 … −8 | Music level; never above −8 dB |
| `music_fade_in_seconds` | `1.5` | 0 … 10 | 0 = no fade |
| `music_fade_out_seconds` | `2.0` | 0 … 10 | 0 = no fade |
| `ducking_enabled` | `true` | — | Duck music under narration |

Example:

```json
{
  "music_path": "assets/worship-bed.mp3",
  "music_gain_db": -18,
  "music_fade_out_seconds": 3.0
}
```

Behavior notes:

- **No music configured:** the render is completely untouched — no
  re-encode, no warnings, byte-for-byte the same output as before.
- **Relative paths** resolve from the project folder; absolute local
  paths also work. Web addresses are rejected — nothing is downloaded.
- **Invalid files** (missing, unsupported, or corrupt) stop the render
  with a clear message naming just the file, and no half-finished video
  is left behind.
- **Duration is sacred:** music conforms to the video's length; the video
  is never lengthened, shortened, and narration is never cut. If a
  narration track somehow runs past the video, the mix refuses rather
  than trimming the voice.
- **How ducking protects narration:** the narrator's own audio acts as
  the control signal for a sidechain compressor on the music — when the
  voice is present the music settles about 10–12 dB lower (audible but
  clearly behind the voice), and about half a second after the voice
  stops it glides back up. The voice itself passes through untouched.

## Works with what you already have

Phase 1 narration settings and Phase 2 premium captions (including the
readability gate) are untouched and continue to work alongside the preset.

## Deferred work

Local-video backgrounds, stock providers (Pexels/Pixabay), AI-generated
imagery, music downloading or catalogues, and any preset editor UI.
