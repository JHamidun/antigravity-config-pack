# Native text, authentic assets and embedded demos

Read when: extending or editing an approved deck, adding one section without redrawing the rest,
editable charts and tables, real logos/portraits/QR/UI, videos that must live inside the PPTX,
short/full routes. This mode supplements the whole-artwork exporter (`exec_sketch.py`). It does
not turn raster lettering into editable text and does not pretend the Manus service was used.
Origin: annual-report, investor and workshop decks (Codex pack, 13.10.2026), adapted to this machine.

## Preserve the donor before adding slides

Inspect the actual latest deck and its source engine, then write a semantic slide inventory:
keep / adapt / new / optional. Reuse an approved slide when it already makes the point. Keep
original photographs, logos, gratitude letters and sharp source PDFs; never regenerate them as
illustrations and never upscale a blurry screenshot. Do not homogenise earlier compositions
into one numbered-list template.

- Few distinct layouts: one visual metaphor, process, comparison, explanatory map, one practical
  prompt, demo, speaker slide. One main argument per slide; operational detail goes to the notes.
- A framework comes before its everyday examples. Timing stays in the private delivery plan, not
  on the slide face, unless the owner asks for it.
- Palettes are separate donors: the black/yellow exec-sketch (`exec-sketch-dark-calm`, the current
  default), the cream/navy/copper classic exec-sketch, a client's own template. Take the palette
  from the source file; do not mix them by default.
- Numbers live in native text, charts or tables; images explain relationships. Native shapes,
  charts and notes: skill `pptx` (python-pptx) or `officecli`. The raster exporter stays the
  standalone fallback for whole-artwork decks.
- python-pptx rewrites every XML part on save. For "change only the notes / one slide", copy the
  original zip entries byte for byte, replace only the affected parts, then compare md5 of the rest.

## Notes a person can actually say

Use the supplied transcript as the voice reference (its examples, vocabulary, rhythm) and drop
its repetition. Write full spoken paragraphs plus a transition to the next slide; explain new
material in the same voice. No agent narration in the speech: "in the available correspondence",
"I cannot claim this", "the sources do not establish", reports on how the files were assembled.
If an uncertainty matters to the audience, state the concrete open question plainly; provenance
goes to the source ledger (`sources[]`). Stage directions and demo recovery stay out of the spoken
text. Re-read every note after reordering or cutting: repeated introductions, references to
skipped slides.

## Video inside the PPTX

1. Make playback-ready copies in the job: H.264 video + AAC audio, with measured dimensions,
   duration, fps and frame count. Match portrait/landscape, never stretch, keep the whole film
   unless an excerpt was requested. Lighter copies can keep every frame and the original AAC
   packets (a recipe, not a promise that every transcode is lossless): keep source hashes and
   check audio parity before claiming unchanged sound. Probe with `video_editor.py probe`
   (skill `video-editor`); full decode: `ffmpeg -v error -i film.mp4 -f null -`.
2. One semantic slide ID per video; the file's SHA-256 is checked before embedding. Place the
   frame in the layout with a poster timestamp and a visible "click to play" cue.
3. A poster, an HTML link or an external URL is not an embedded film. A local offline gallery
   is a fallback and a separate artifact.
4. Named shows (short / full / video-only) are built from explicit semantic IDs and delete nothing.

```sh
python -B scripts/pptx_media.py inspect deck.pptx --out inspect.json   # offline: notes, charts, media sha256 per slide, linked_media, named shows
cp templates/media.json job/media.json                                 # fill paths, sha256, placement in points, semantic IDs, shows
python -B scripts/pptx_media.py plan job/media.json                    # validate only
python -B scripts/pptx_media.py embed job/media.json                   # NEW pptx; existing output refused; source opened read-only
```

`inspect` needs only the standard library. `embed` needs Windows PowerPoint and pywin32; it never
installs anything, uploads nothing, and quits PowerPoint only if this run started it. Afterwards it
checks that the source file is byte-identical, that each film's hash sits on its own slide and that
the saved named shows match the manifest. A non-empty `linked_media` on a slide means the film is
NOT inside the file. Without PowerPoint, python-pptx `shapes.add_movie` embeds a video with a
poster frame; run `inspect` on that result the same way.

## Checks before delivery

- Render and read every slide and all notes; compare size, hashes, slide count.
- `inspect` is a structural check. Playback stays unverified until someone presses play in PowerPoint.
- Native text with embedded fonts: do not judge by `Slide.Export` (it draws Arial whatever is
  embedded). SaveAs PDF (`ppSaveAsPDF` = 32) and check the font names in the PDF with PyMuPDF `get_fonts`.
- If a host validator rejects a heavy deck, make lighter verified copies and rebuild; do not patch
  the validator and do not silently drop videos.
- The PPTX goes to the owner. Participants, the site and mailings get the PDF (the notes live in the PPTX).

## Quick start and command table (pptx_media.py)

Moved here from SKILL.md so that file stops growing.

Nothing here calls a provider or uploads.

```bash
S=~/.claude/skills/manus-slides; J=<job folder>/my-deck
python -B $S/scripts/pptx_media.py inspect $J/deck.pptx --out $J/inspect.json    # notes, charts, media sha256 per slide, linked_media, named shows
cp $S/templates/media.json $J/media.json                                          # paths, sha256, placement (points), semantic IDs, shows
python -B $S/scripts/pptx_media.py plan  $J/media.json                            # validate only, writes nothing
python -B $S/scripts/pptx_media.py embed $J/media.json                            # PowerPoint COM -> NEW pptx, existing output refused
```

`inspect` is structural; playback counts as verified only after pressing play in PowerPoint.

| Command | Usage | Description |
| ------- | ----- | ----------- |
| `inspect` | `inspect <deck.pptx> [--out report.json]` | Offline, stdlib only: ordered notes, chart parts, media sha256 per slide, `linked_media` (a link is NOT an embedded film), named shows |
| `plan` | `plan <media.json>` | Validates paths, sha256, placement, semantic slide IDs and shows; writes nothing |
| `embed` | `embed <media.json> [--out report.json]` | Windows PowerPoint + pywin32: adds the films to a NEW pptx (source opened read-only), sets posters and named shows, reads everything back by hash |

Run it, do not read it (`--help`). It refuses an existing output and overwriting the source, installs and
uploads nothing, and quits PowerPoint only if this run started it. Manifest template: `templates/media.json`.
Next step for a PDF handout with clickable films: `pptx_video_rects.py` reads the embedded ones (section «PDF деки с кликабельными видео»).
