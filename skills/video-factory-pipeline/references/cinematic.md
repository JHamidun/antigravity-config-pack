# Narrative, cast and continuity

Production-level layer (passports, approval chain, state ledger) over the owner's prompt-level craft, which already lives in `video-generation/engines/higgsfield/references/`: `prod-cinedance-v4.md` (Seedance prompt director), `prod-acting.md` (ACTING SYSTEM), `prod-lira-image.md` (stills) and `cinematic-subagents-schemas.md` (State Ledger inside the 5-agent chain). Read those for how to write a shot prompt; read this file for what to approve and record before and between shots. These are selectable production practices, not a claim that a single prompt guarantees acting.

## Story bible (project data)

Write a compact bible with premise, emotional question, world rules, chronology, relationships, character wants/fears, irreversible decisions, locations and open narrative questions. For adaptation, cite the provided/local book edition and scene anchor; label an invented connecting event as adaptation. Do not load an entire book into every worker or mix two editions unnoticed.

For a series, maintain episode start/end state and recap only facts needed for this episode. Stable actor IDs are not episode-specific names. If a character lies, the spoken line and objective world fact differ; the ledger records both intentionally.

## Character approval chain

1. Face/identity reference: readable neutral expression and lighting, no obstructive props.
2. Costume version: front/back and material details; preserve face and proportions.
3. Full-body turnarounds/scale: stable neutral background, clear silhouette, hands and footwear.
4. Acting audition: one subtle and one heightened emotion in the intended visual style.

Use a normal head-inclusive identity sheet by default. A headless costume/body plate is a specialized compositing aid, not the identity master. Flat light belongs to reference clarity; directional cinematic light belongs to the scene. Never apply both contradictory sheet recipes by accident.

Passport: stable ID, age/presentation, facial landmarks, body silhouette, approved reference paths/hashes, costume versions, handedness, gait, recurring gestures, prohibited accidental changes and approval evidence. Use visual descriptors that can be verified, not only personality adjectives.

## Voice passport and continuity

Store provider, exact verified model ID, voice ID, settings, language, pronunciation dictionary and approved reference sample in the project. A user-facing nickname such as "my Pro voice" is not enough to select the correct clone/version; resolve it from the user's existing evidence/config and current provider metadata without exposing secrets.

Map every line to a speaker and voice passport. Lock the speaker's timbre and accent; mood varies with the scene, not by changing actors. Audition paired neighboring replies before a patch. For generated in-scene dialogue record the original audio source too: replacing only one line with TTS can make the speaker sound like another person even with a matching name.

Dialogue directions include intent/subtext, intensity, pace, breath placement, addressee and exact words. Mouth remains closed outside that speaker's line unless intentional visible action says otherwise. No claim of natural delivery or lip sync without listening/viewing.

## Location passport

Record geometry, materials, entrances, fixed landmarks, camera side/axis, practical light sources, scale and time/weather versions. Generate an empty establishing plate before character inserts when geometry matters; make reverse angle from the same map rather than a new unrelated room. Keep screen direction/eyelines explicit across shot-reverse-shot.

## Shot design

Use the final prompt architecture of `prod-cinedance-v4.md` (scene context, references, location map, first frame and blocking, format, optics, camera, action timing, physics, lighting, audio, constraints), or the prompt sections of the production ledger when it is installed. Each shot also records purpose, actor identity/state, timed beats, exact speech/acting and continuity. A simple insert needs fewer words; omit irrelevant prose, not necessary controls. Compiler must never silently truncate its result.

Use cause → reaction → decision, not consecutive wide tableaux. Vary shot size with emotional function. Save close-ups for changes of thought; reserve fast cuts for urgency. Generate a live-action insert when the event requires real internal motion (typing fingers, fabric, machinery), rather than drifting a sticker to pretend it happened.

## State ledger

For each shot store before/after: location, time, costume, props and hand, damage/dirt, spatial positions, emotional knowledge and who has heard which fact. A change between shots must have an explicit event or time jump. Do not accidentally heal a wound, move a prop to the other hand or teleport a person because individual frames look attractive.

Quality checks compare neighboring approved frames and moving clips. Contact sheets find gross drift; motion review catches warping, jitter, lips and hands that still images miss. Repair only the actual continuity break and preserve the approved rest.

## Optional motion transfer

When a reference performance matters, discover the current provider's supported motion-transfer tool. Explicitly map source performer → target character; decide whether body, camera or both should transfer, which objects stay fixed, and whether audio is retained/replaced. "Body Copy", "Camera Copy" and "New Camera" are creative intents, not assumed API enum values. Do not assume the output is silent: inspect the actual audio stream and rights/permission for reference media.
