# Choosing a Narration Voice (Local, Free)

OpenMontage can list the narration voices installed on this computer, let you
pick one, and play you a short preview before any full video narration is made.

## What you can do

- **See your voices** — every installed Piper voice is listed with its name,
  language, quality, and gender. If a voice doesn't say whether it is male or
  female, it is shown as **unknown** — the system never guesses.
- **Pick a voice** — choose a voice by its exact name. If that voice isn't
  installed you get a clear error; another voice is never swapped in silently.
- **Prefer male or female** — if your installed voices include gender
  information, you can say "use a female voice" instead of naming one.
- **Set speed and tone** — speed: `slow`, `normal`, or `fast`; tone:
  `neutral`, `warm`, or `steady`.
- **Hear a preview first** — an 8–10 second audition clip is generated with
  your exact chosen voice and settings so you can approve it before a full
  narration is produced.

## Where your choices are stored

Your choices live in a small file called `narration_settings.json` inside your
project folder, so each video project remembers its own voice.

## Adding gender info to a voice

If a voice shows gender **unknown** and you know what it is, create a file
next to the model named `<voice>.onnx.meta.json` containing:

```json
{ "gender": "female" }
```

## About premium voices

Premium (paid) narration voices are not part of this phase. When they arrive,
they will always be opt-in, show a cost estimate first, and be protected by
the same daily spending limit as every other paid feature.
