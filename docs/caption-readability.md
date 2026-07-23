# Premium Captions That Stay Readable

OpenMontage can burn captions into your videos with a premium look that
stays readable no matter what is behind them — a bright sky, a dark room,
or busy moving footage.

## The premium_high_contrast preset (the default)

Every caption is drawn as **white text with a strong dark outline** on a
**soft, semi-transparent dark rounded panel**. Because the panel sits
between the text and the scene, the background can never wash the words
out. Captions are centered, limited to **two lines**, wrapped
automatically, and kept safely away from the edges of the frame.

## Settings you can change per project

Stored in `caption_settings.json` inside your project folder:

- **caption_preset** — which caption look to use (default: `premium_high_contrast`)
- **caption_font_size** — text size (sensible limits are enforced)
- **caption_max_lines** — 1 or 2 lines, never more
- **caption_bottom_margin** — how far above the bottom of the frame captions sit
- **caption_panel_opacity** — how dark the panel is (always semi-transparent)
- **caption_safe_area_override** — reserve the lower part of the screen for
  important graphics; captions automatically move up to stay clear of it

## On by default in normal exports

When a production export burns captions and caption timing data is
available, OpenMontage uses this premium system automatically — no setup
needed, even without a `caption_settings.json`. The older plain subtitle
burn remains only for the rare case where caption timing data doesn't
exist for a subtitle file.

## The automatic readability check

Before a captioned video is finalized, OpenMontage samples a frame at each
caption and verifies — deterministically, on this computer, at no cost:

1. the dark panel is really there behind the text,
2. the text-to-panel contrast is strong,
3. the caption sits inside the safe region (never touching edges or any
   reserved lower-screen area),
4. no more than two lines actually rendered.

If any check fails, the export is **blocked** and the report tells you the
exact timestamp and reason. The machine verifies contrast, placement, and
line limits — the final "does this look right?" approval is always yours.
