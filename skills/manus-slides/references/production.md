# Production and release gates

## Input contract

Identify the exact current program and template. Extract slide text, notes, imagery, metadata,
logos, fonts and dimensions. Do not infer the syllabus from a visual sample deck. Confirm
which previous conference notes are the tone/reference and which facts belong to this lesson.
Do not fabricate information while transferring a speaker slide.

## Editorial map before image generation

For each stable slide ID specify: title, exact visible text, argument drawn visually, palette,
full spoken paragraphs, stage directions and sources. Generate the illustration only after
the content makes sense. Image prompts are not the source of truth for facts.

The first slide explains what participants will learn. If a speaker slide follows, put the
self-introduction there, not twice. Before a live build, provide the minimum conceptual base:
where the work happens, what the agent receives, what gets created and how to verify it.
An installer may handle setup; that does not remove the need for orientation.

## Notes (see full standard in `references/speaker-notes-canon.md`)

Write ready-to-speak paragraphs in the speaker's actual voice, not a slide summary or a bullet list re-read aloud.
For every conceptual/framework slide, use the 3-paragraph storytelling structure (`160–260` words):
1. **Origin Story (Предыстория)**: who created the model/term, when, in what historical/company context, and what pain it solved (e.g., Dave Snowden's Welsh word *Cynefin* at IBM 1999; WWII Melanesian airfields & bamboo planes in Cargo Cult; Snowbird 2001; Toyota & US supermarkets in Kanban; Bruce Tuckman's 1965 US Navy study; Robert Greenleaf at AT&T 1970).
2. **Deep Mechanism Unpacking**: explain every element and causal link on the slide (all 4 quadrants + central *Disorder* in Cynefin; all 5 tiers of Lencioni's pyramid bottom-up; all 5 stages of Tuckman and why no Storming means artificial harmony).
3. **Practical Case / Failure Mode**: ground in a real speaker/business case with concrete metrics or a classic industry case (Kodak 1975, FBI Sentinel, Brooks's Law) + bridge to next slide.

For video cases, always pair a pre-video context+question slide (full drama, numbers, constraints — e.g. Apollo 13 at 320,000 km, rising CO2, square cartridge in round socket) with a post-video management debrief on the video slide.
Run `voice_stats.py` after authoring: target average sentence length `11–16` words, short (`<=5` words) `<=15%`, `banned: none`. Keep stage directions (`[СЛАЙД]`, `[ЧАТ]`, `[ЕСЛИ В ЗАЛЕ]`, `[ВИДЕО]`, `[ТАЙМИНГ-ТЕМП]`) in `notes.stage` and out of `teleprompter.txt`. Store paragraphs as array items; do not hard wrap lines.

## Proof and batch

Approve a representative light and dark slide first. Use explicit per-slide IDs. Bind actual
art with SHA256 and prompt signature. Never reuse images solely because a filename exists.
Check stale bindings when content, palette or asset reservations change. Keep source images
unchanged; build into a new directory. No automatic regeneration or provider cost in the build.

## Visual inspection checklist (every slide)

- Exact words and numbers; Cyrillic vs Latin lookalikes; no repetitions/truncation.
- One visual argument; arrows and object relationships make sense.
- Readable at playback size; not only at 4K zoom.
- No stretch, missing edge, unintentional strip, duplicated frame or empty logo placeholder.
- Authentic logos/portrait/QR preserved; no personal files behind UI screenshots.
- Full notes matched to the correct ID after reordering.
- Consistent PPTX slide count, dimensions, notes, PDF and image exports.
