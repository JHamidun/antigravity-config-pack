# Route C execution: preflight, spend, retries, delivery

Procedure for a narrative film, series episode or hybrid (route C in `SKILL.md`). It sits between the stage design in [microdrama-workflow.md](microdrama-workflow.md) and the checks in [creative-review.md](creative-review.md). The stage prompts of route A (`stage-6-operator.md`) stay authoritative for reels built through the envelope; use this file when a generation route has to be chosen, admitted and reconciled by hand. It carries no model IDs, prices or account promises: those are read from the live tool, never from this file.

## 1. Recover, then brief

Inspect the project folder before choosing anything: `production.json` (ledger), `story.json`, `script.md`, `edit.json`, receipts, final files, open issues. Continue from there; never restart the whole film from a stale plan.

Record purpose, audience, aspect, duration range, platform, language, footage on hand, references and publishing scope. Ask only for decisions that cannot be recovered and that change the result. A vertical story is not forced into a fixed 30-second template. Pick the form (microdrama, reel, animation, existing footage, hybrid) and initialize the ledger from `video-generation`; a draft is deliberately missing capability and approval fields, so it cannot pass the ready gate by accident.

## 2. Pick the tool by the required result

| Required result | Route here | Boundary |
|---|---|---|
| Identity sheet, location plate, keyframe, image repair | `image-generation`; open every output with Read | One supported reference mechanism per call. Passports and hashes live in the ledger. |
| Performed action: real hands, a changing face, cloth, machinery | `video-generation` (Runway/Seedance, Veo, Higgsfield, whichever the live check admits) | Needs internal subject motion and contact. Zooming or sliding a still is not equivalent footage. |
| Transfer a reference performance or camera, replace a subject in a clip | The provider's motion-transfer or object-replacement mode, only if the live check shows one (for Higgsfield start from `video-generation/engines/higgsfield`) | Say which input is the driving video and which are identity references; record what moves, what stays fixed, and whether audio is kept. Preset names are creative intents, not API values: resolve them from the live schema. |
| Actor dialogue, narration, ADR | `elevenlabs` or the chosen provider's speech tool, with an approved voice passport | Exact speaker-to-voice binding and a contextual audition (neighbouring lines), not an isolated sample. |
| Replace audio and re-animate the lips | `heygen` lip-sync or the provider's own lip-sync | A separate capability from an audio mux. Uploading media needs authorization. |
| Score, ambience, Foley | `suno`, `ace-step`, ElevenLabs music, Runway music tool | Never route music to a speech tool. Check the real length of what came back. |
| Cuts, probe, mux, technical QA | `video-editor` | Edits existing media; it does not generate acting or lip sync. |
| Multi-shot story cut and final review | `video-montage` (EDL, `review_cut.py`; the receipt gate `review_gate.py` once the montage update is installed) | The basic renderer makes hard cuts, not an arbitrary multitrack mix. |
| Product or UI graphics, typography | `video-shotcraft` | |
| Drawn, collage or cartoon accents | `code-cartoon`; lessons from approved recordings go to `sketch-course-video` | Procedural motion is a medium, not a substitute for filmed performance. |
| Captions, transcription | `deepgram` or another observed ASR | ASR timing is not proof of exact delivery or pronunciation. |

## 3. Preflight before every generation route

1. Recover the approved brief, input hashes, passport versions, output destination, edit intent and explicit budget. Keep `no_music`, language and exact dialogue intact.
2. Discover the tools in the current session (ToolSearch, `claude mcp list`, the skill's own `models` or `profile` command). A file on disk authorizes and executes nothing.
3. Read live capability: connected workspace and plan, exact model and mode, accepted input roles, duration, aspect, resolution, reference counts, prompt limit, output audio, billing unit. A visible balance is not spend approval.
4. Store the capability evidence in the ledger with a timestamp and a hash; refresh it after a plan or schema change, and never extend an old timestamp without a new observation.
5. Compare every requested control with what the route supports. An unsupported duration, a clipped prompt, a dropped reference or an implicit audio change sends the plan back for a deliberate rewrite or split, or for an explicitly approved alternative. Nothing is silently rounded, truncated or dropped.
6. A cost estimate is not always free of side effects: it can import a reference URL into the provider's media library, which is an upload. Get upload authorization once and reuse confirmed IDs.
7. Confirm the spend ceiling and the attempt and concurrency limits for this route. Subscription-included, Unlimited and free flags need live eligibility evidence. Credits, a paid API and a subscription are separate routes with separate balances; a slow queue, an auth failure or an empty balance never permits a hidden switch to another route, account or provider.
8. Compile the immutable request plan, read both the runnable requests and the blocked jobs, map the fields to the current tool schema, and submit only the approved job. Record the request hash and the task ID immediately. A local idempotency key does not deduplicate remotely unless the provider documents that.
9. Unknown outcome (timeout, hung UI, lost connection) means: find the existing remote task and reconcile it. Do not press Generate again. Keep submitted and unknown attempts in the ledger.
10. Verify what actually arrived: type of file, local copy, decoded duration and streams, reference identity, sound, spend receipt. Output stays unreviewed until the final creative gate.

## 4. Voice, lips and music

- Lock `speaker_id -> voice passport -> approved voice, version, settings, sample`. A voice ID is project data, never a default copied from a skill.
- Decide before generating: native in-scene dialogue, separate TTS plus lip sync, off-screen narrator, or silent performance. Do not stack independent voices or music over native audio without a stem plan.
- A speaking shot needs measured word and phrase windows, breath tails, listening reactions and room for pauses. An overfull line is edited or split on purpose, never sped up or cut mid-word.
- Keep dry speech, production audio, room tone, Foley, score and the final mix as separate immutable sources. Listen for doubled breaths, chopped consonants, timbre seams and ambience gaps.
- Choose music by dramatic function and exit point. Honor silence and no-score decisions. Verify actual length, absence of vocals when it must be instrumental, rights, and the mix under dialogue.

## 5. Retries, revisions, money

- Submit a small representative batch first and make it the hardest mechanism (hands on an object, a recurring face, lip sync, reference motion, a sound splice). Freeze what is approved and change only the mechanism that failed.
- Respect the concurrency measured for the route, not a generic wave size. Waves of four belong to route A stage 6.
- A retry changes one named defect and stays inside the attempt and budget limits. After any receipt the generation inputs are frozen: a changed prompt or reference gets a new shot and job revision ID, and the old receipts stay valid.
- Cancelling stops new work; in-flight jobs are reconciled, and cancelled charges are not assumed to vanish.
- The budget covers images, video, voice, music and paid review. Buying a subscription, raising spend, uploading publicly, sending and publishing each need their own authorization, and testing this system authorizes no paid generation.
- Report real receipts apart from estimates and subscription allocations. Count retries, rejected generations and unknown charges. Included is not zero cost, a queue that is slow is a throughput limit and not a measured capacity, and one successful sample never becomes an episodes-per-day promise.

## 6. Gates and delivery

Two independent gates, kept apart: technical (full decode, planned against actual duration, stream starts and rates, peaks and silence, dimensions and safe zones, source and final hashes) and perceptual (the whole final file watched and listened to at natural speed, then the flagged intervals). The editor tool produces evidence, not taste. The review receipt is bound to the final file's SHA, so any later audio or video change invalidates it. See [creative-review.md](creative-review.md).

The completion report gives the real final absolute path or preview, duration, confirmed generation cost against subscription allocation, review results and unresolved limits. A prompt, a draft render, a contact sheet or a technical-only pass is never called a finished film.

Delivery is the exact reviewed file. For Telegram attach the video to the intended formatted post and read the result back; a text-only message is not media delivery, and a URL painted onto a frame is not an active link. Publishing and sending are separate authorized steps, never an implicit last step of the pipeline (the owner's standing rule is an explicit «публикуй»; drafts go to the owner first).
