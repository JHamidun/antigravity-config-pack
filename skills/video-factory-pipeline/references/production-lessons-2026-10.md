# Production lessons: acting, voice, music, recovery and acceptance

These are portable procedures derived from real October 2026 productions. They are not the owner's project canon, private dialogue, voice defaults or permission to reuse a book/person/performance. Use each rule only when the current project calls for it.

## Before footage: make choices observable

1. Start with a causal spine: a person wants something, meets pressure, makes a costly choice and creates a changed state. Define the beginning and ending prop/character states. A list of impressive shots is not a story.
2. Keep source facts separate from invented dialogue/actions. Bind source bytes and exact screenplay revisions. An adaptation's new line is not a quotation from the source book. Record the current user's source-rights instruction without inventing a publisher/source approval.
3. For each scene, define readable geography, blocking, acting intention, reaction and the protected payoff. Wide/medium/reverse/detail are tools, not a fixed quota. A deliberately still reaction can be correct.
4. `story.json` is the narrative contract; `production.json` is the **single execution ledger**. Derived indexes and check records may support these authorities, never compete with them.

## Dialogue-first when the provider's acting voice fails

- Cast a reviewed voice passport for this project. The generated **recording**, not merely a voice ID, is the immutable actor reference. Lock PCM hash, exact text, pace, emotional intention and accepted pause structure.
- Plan generation around the real clause duration. If a footage provider produces dialogue, keep it only as a sync/performance guide when appropriate; do not quietly keep its poor voice in the final mix.
- Do not split a badly spoken word out of a moving phrase by default. A whole clause can be more natural; verify that it fits the protected final window without changing speed or pitch.
- Context-linked TTS requests can help continuity, but a reused voice ID does not guarantee the same timbre. Listen to accepted full phrases and compare transitions in the actual encoded film. The voice comes from the project's voice passport (for the owner's own voice see the `elevenlabs` skill); never hard-code a voice ID in a script or a prompt.
- Prototype fictional voice designs as short bounded auditions (`video-generation/references/voice-auditions.md`, if the video-generation update is installed). A design-only audition is not an approved production passport or a license to impersonate someone.

## Music is a separate bus

Keep dry dialogue, ambience/foley and score separate until the final mix. Quiet clauses can escape threshold-based sidechain compression. Use the actual dialogue windows to attenuate only music with a short attack/release. Do not fix intelligibility by stretching the actor, globally raising the mix or normalizing every source separately.

A room-tone donor containing an inhalation repeats that inhalation when tiled. Review the donor, then use an overlap crossfade; correlate suspect residuals to find repeated waveforms. Correlation and LUFS are diagnostics. They do not replace listening.

The audio-repair flow of `video-editor` (`references/audio-repair.md`, `scripts/audio_repair.py`; present only after the video-editor update, so check that the files exist before citing them) implements whole-window replacement, music-only cue ducking, crossfaded ambience loops and a repetition diagnostic. It preserves exact pre-encode PCM outside approved repair windows and checks copied video packets/timestamps. It makes no post-AAC sample-exactness claim.

## A UI timeout is not a failed generation

After a Generate/upload/continue action with unknown outcome, locate the existing remote task and reconcile. Do not click again merely because the local transport timed out. Preserve unknown/submitted attempts in the execution ledger. Any change of provider mode, budget pool, reference or payload requires explicit new admission; no silent credit-API fallback from an Unlimited browser route.

A quoted job is not an executed shot; an authorized continuation still needs an actual artifact/receipt. Preserve quote vs provider-reported charge vs measured output separately. Cost unknown remains unknown.

## Continuity fixes need a declared decision

A stable spatial reference can accidentally restore an earlier prop state. Review both geometry and current state. When an explicitly accepted small VFX correction repairs the story payoff, keep the raw shot, record the correction and validate foreground occlusion. Do not relabel the raw generated shot as if it had correct continuity.

## Acceptance is bound to the final encoded SHA

Keep five separate observations: structural/script tests, technical decode/timing, sampled images, actual audiovisual review and owner decision. Screenshots prove neither sound nor performance. ASR can mishear a line; broad AV-model transcripts can omit one. Compare the approved phrase, final encoded audio and protected waveform windows before diagnosing missing speech or sync.

Any new mix/reencode invalidates the old final review. Review the full actual final, plus dense windows around repaired dialogue, breaths and transitions. State whether lip sync was sampled, phoneme-inspected or left uncertain. No automatic score establishes biometric identity or perfect sync. A release with notes may be useful without being an owner-approved/published film.

## Navigation

- Request/attempt/cost/reconciliation authority: sibling `video-generation/scripts/production.py` (the ledger; see [narrative-execution.md](narrative-execution.md) for the discipline around it).
- Source, causal beats, creative review and exact compiler projection: `scripts/story.py` ([story-contract.md](story-contract.md)).
- EDL arithmetic, hard-cut export and the final-file review receipt: sibling `video-montage/scripts/edl_render.py` and `review_gate.py`.
- Final media probe/cut/mux/full-decode/contact API: sibling `video-editor/scripts/media.py` (after the video-editor update; before it, `video_editor.py` covers probe, cut and mux).
- Surgical sound repair: sibling `video-editor/scripts/audio_repair.py` (same condition).
- Current voice/music access: the skill or tool chosen for the project (`elevenlabs`, `suno`, Runway or Higgsfield tools); credentials and paid calls are outside these offline CLIs.
