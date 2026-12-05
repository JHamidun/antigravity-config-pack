# Story v3 — how to build one clip

Format approved from the pilot story (1080×1920, 30 fps, reference brand: ExampleProduct) and generalized for stories cut
from a webinar recording. One agent builds one clip. Never edit `src/` from a per-story build (all stories share it)
and never another clip's folder. Full route: `../../references/webinar-stories.md`.

## 0. Project

```
npm i                                      # or a junction node_modules -> a shared Remotion runtime (same versions)
python tools/render.py bundle              # src -> out/bundle, once (~1–10 min, longer on a loaded machine)
```
`public/fonts/` — Manrope (OFL) static weights; `public/common/` — `logo-dark.svg`, `logo-light.svg`, `music.mp3`
(bed of the CTA scene), `art-bot.png` + `art-bot.traces.json` (drawn with tools/gen_art.py + tools/trace_art.py).
`tools/render.py` copies `public/clips/<id>` into the bundle before every render/still, so a new clip never needs a
re-bundle; only a change in `src/` does.

## 1. Media

`public/clips/<id>/edl.json` (audio pieces, B-roll, crops, caption fixes — schema in the docstring of
`tools/prep_from_recording.py`) → `python tools/prep_from_recording.py --job <webinar job.json> <id>` →
screen.mp4 / result.mp4 (2160×1262 = panel aspect), face.mp4 / result_face.mp4, voice.wav (−16 LUFS), words.json,
media.json (process_dur, result_dur, cuts, piece map), sheet_screen.jpg / sheet_result.jpg (0.1 grid, story time).
Edit the EDL and re-run if a cut is wrong (temp pieces are keyed by content, never stale). Frame counts are exact.

## 2. story.json — every field

Clock: process `0 … process_dur`, result `process_dur … +result_dur`, CTA after;
`frames = round((process_dur + result_dur + 7.5) * 30)`. A Telegram story is cut at 60 s: keep the whole video ≤ 59 s
(shorten the CTA to 6.3 s before cutting speech; then tighten in-phrase hesitations, re-checked by Deepgram on voice.wav).

- `eyebrow` — where the recording is from («С открытого эфира …»).
- `hook.title` — 2 lines, each ≤ 16 characters, a claim a viewer wants to see proven. `hook.end` — 3.0–4.0 s, cut at
  a pause in `words.json`, never mid-word.
- `title` — the live header, 2 lines ≤ 22 characters, the story's headline in plain words.
- `process.zooms` — 2–4 jump-cut zooms onto the part of the screen the speech is about: `{start, end, rect:[x, y, w, w]}`
  in fractions of the raw screen frame (**w and h equal** — keeps the aspect). Outside zooms the whole frame is shown.
  Pick rects on `sheet_screen.jpg` (grid = tenths).
- `steps` — 2–5 steps, labels ≤ 18 characters, verbs. `active` runs from the word that names the step; gaps are fine —
  the tracker holds the latest started step, the idle pill («N шагов — смотрите по порядку») shows only before the first
  step (do not stretch the last step past the CTA to hide a flash, that was the pre-30.09 workaround). `spot` = the 2–6 s
  where the target is visible; `target` = `[x, y, w, h]` in **raw frame fractions** (mapped through the active zoom). The
  word that names the step starts `spot`.
- `sketches` — 1–2 drawn scenes that replace the screen panel for 2.5–4 s: where the speech explains an idea the screen
  cannot show, or where the screen must be hidden (private data). Never over the only moment the real result is visible.
  `draw` ≈ duration − 0.6 s.
- `cta`, `button` — the CTA scene and the clickable story area (one rect for the whole video, the button never
  disappears); verified claims only. The link itself is NOT in the video: the button is drawn, the story's link area is
  laid over it at publishing, so a link change needs no re-render. Optional: `cta.lead` (line above the items, default
  «Бесплатный бот в Telegram»), `cta.sub` (line under the button, default `cta.bot`), `cta.tgIcon` `lead|sub|none`
  (default: on the default lead, else on the sub line that carries the Telegram address), `cta.music` (path under
  public/ — a bed under the end card only; the story-level `music` below is the fuller option). Set lead/sub/tgIcon
  ONCE for a whole series and give every producer the same values; one line each — a long lead plus the icon wraps
  into the first item.
- optional (sound design — decided per series, not banned): `music` `{src, volume?=0.12, duck?=0.6, underCta?,
  fadeIn?=0.6, fadeOut?=1, trimBefore?, loop?=true}` — a bed for the whole story; `faceEnv` (the voice envelope from
  `tools/face_env.py`, needed even without a portrait) ducks it under speech with a fast attack and slow release.
  `sfx` `[{src, at, volume?}]` — one-shot effects on the story clock; `sfxAuto` `{zoom?, step?, cta?, volume?=0.35}` —
  a whoosh on every zoom start, a pop when a step's spotlight lands, a riser that ends at the CTA (`false` turns one
  off; default kit from `python tools/sfx_synth.py` → public/common/sfx/). Sources for a bed: skill `ace-step` (local,
  free), `suno`, `elevenlabs` (music ≤ 30 s, SFX, and the owner's own voice for voiceover). Every generated track goes
  through `python tools/audio_check.py <file>` before the mix (exit 1 = noise or silence), then a fragment by ear.
- `words` — `words.json` as is.
- optional (webinar stories): `result` may be absent (idea / invite story); `result.title`, `result.stamp` (default
  РЕЗУЛЬТАТ), `result.zooms` (story clock); `doneText` — tracker text during the result; `cuts` — copy of
  `media.json.cuts` (the face circle alternates framing at every hard cut); `process.faceLabels` — `[{start, end, text}]`
  chip under the face; `callouts`:
  `{type:'chat', start, end, title?, messages:[str|{text,hi}], every?}` anonymous chat bubbles (NO names),
  `{type:'tally', start, end, title, bars:[{label, value, hi?}], note?}`,
  `{type:'stat', start, end, title?, items:[{value, label, prefix?, suffix?, hi?}], note?}` (count-up),
  `{type:'note', start, end, text, x, y, arrow?}` (handwritten note with an arrow),
  `{type:'question', start, end, text, label?}` — a participant's question as a paraphrased card («ВОПРОС ИЗ ЗАЛА»),
  never their voice, face or name.
- face: the speaker's LIVE face from the recording (`process.face`) is the default and what the owner wants — even when
  it is a small Zoom tile (the face ≈ 78–96 px in 4K): crop it per piece with the slot changes, upscale with Real-ESRGAN
  x4plus (`~/tools/realesrgan/realesrgan-ncnn-vulkan.exe -n realesrgan-x4plus -s 4`, cache by source frame),
  then 440×440. Measured 30.09: at the real 220 px circle it is clean and flickers no more than a plain stretch; face
  restoration models were not used (they can change identity). Owner, 30.09, about a studio photo in the circle:
  «а почему кружок, видео же есть уже в записи».
- optional, last resort (no face video at all): `portrait` — a sharp studio photo in the clip dir, `faceEnv` — voice
  envelope per story frame from `python tools/face_env.py <id>` (re-run after every voice re-cut; it also ducks the
  music). Replaces `process.face`/`result.face` with the portrait and a ring that breathes with the voice. Never someone
  else's face.

## 3. Drawings

`public/clips/<id>/art_spec.json`: one `art-hook` (1:1) and one entry per sketch (16:9); `subject` in English: concrete
objects that show the idea of that moment, simple robots/laptops/documents/arrows, no text.

```
python tools/gen_art.py public/clips/<id>/art_spec.json
python tools/trace_art.py public/clips/<id>/art-hook.png paper public/clips/<id>/art-hook.traces.json
```

The style is fixed in `gen_art.py` — GRAPHITE pencil + crosshatching + restrained coral, not navy ink, not vector art
(navy is only the text colour). Look at every PNG: no letters, nothing touching the edge, the idea readable. Regenerate
a bad one by deleting it and rerunning.

## 4. Render and check

```
python tools/render.py still <id> <frame> [<frame> ...]        # proofs -> out/proof/
python tools/render.py render <id> --concurrency 6 --out out/<id>_raw.mp4
python tools/fix_av.py out/<id>_raw.mp4 out/<id>.mp4            # ALWAYS: Remotion AAC priming = audio 42.7 ms late
```

At most two renders at once (lock slots with the owner's PID — a killed render's slot is taken over; `out/STOP` stops
retries), BELOW_NORMAL, every call retried (headless Chrome misses its start window on a loaded machine). Several
agents in one project: add features as story.json props, not as forks of `StoryV3.tsx` (four forks on 30.09 = four
different end cards); a fork that cannot be avoided gets its own entry and bundle —
`render.py bundle --entry src/index_x.ts --bundle out/bundle_x`, then `--bundle out/bundle_x --comp StoryX`. Budget on
a busy machine: bundle ≈ 8 min, one still ≈ 2 min, a 55–60 s story ≈ 20 min — prefer one full render + a 0.5 s sheet
to a dozen stills. Look at a contact sheet: the spotlight sits on the thing the voice names; captions never cross the
face; the hook drawing finishes before the cut; the CTA scene is complete; no white line at the bottom (Zoom share
frame at y ≈ 0.964 — base crop `[0.037, 0, 0.96, 0.96]`). Re-check A/V against the source by cross-correlation
(expect 0 ms after fix_av).

## 5. Privacy

Private data never reaches the frame: personal chats, e-mails, phones, logins/passwords, keys, IP addresses, client names
without consent, participants' names in the Zoom strip (never show the strip). If such data is on screen and the speech
needs that moment, cover it with a sketch instead of blurring. Chat callouts are anonymous.

Blur only that. Skill names, demo-project names, menus and lists of the speaker's own interface stay readable — the
owner on 30.09: «это как раз было не критично», «приватность в рамках интенсива внутреннего не так критична». A grey
band over harmless text reads as a hidden secret and costs a re-render. What is blurred is blurred in every shot:
define blur rects on the raw source frame and clock, not per zoom — in z2 a paragraph was blurred in the zoom and
readable in the wide shot. Small screen text is readable on pause at story scale (paths in Claude tool lines, e-mails
in a git config): scan with `tools/ocr_privacy.py scan` and burn with `tools/ocr_privacy.py burn` (see
`references/webinar-stories.md` §7).

Return: path to the mp4, the zoom/step/sketch decisions in one line each, anything for the owner to decide.
