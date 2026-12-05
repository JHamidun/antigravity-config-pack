# API contract and case boundaries for scripts/provider.py and scripts/alignment_audio.py

Read when: running `provider.py` (preflight, tts, music), `alignment_audio.py` (prepare, finish, stitch),
or deciding whether a pipeline result may be called verified. Facts below were checked on 14.10.2026
against the docstrings and types of the installed `elevenlabs` SDK (2.65.0) and the docs search; the Codex
pack's reading of the docs on 13.10.2026 agrees. Model IDs are observations, never defaults.

## Endpoints the helpers use

| Call | Contract |
| --- | --- |
| `GET /v1/models` | Account-visible models. Fields used: `model_id`, `can_do_text_to_speech`, `can_use_style`, `can_use_speaker_boost`, `serves_pro_voices`, `requires_alpha_access`, `maximum_text_length_per_request` (the limit the helper enforces; per-tier `max_characters_request_*` fields also exist). A missing field means unknown, not false. |
| `GET /v1/voices/{voice_id}` | `category`, `fine_tuning.state` (model id -> `fine_tuned` / `not_started` / ...), `high_quality_base_model_ids`. |
| `POST /v1/text-to-speech/{voice_id}/with-timestamps?output_format=` | Body: `text`, explicit `model_id`, `voice_settings`, `language_code`, optional `seed` (best effort, not a guarantee of identical audio). Response: `audio_base64`, `alignment`, `normalized_alignment`, each with `characters`, `character_start_times_seconds`, `character_end_times_seconds`. |
| `POST /v1/music?output_format=` | `output_format` is a QUERY parameter (`auto` or `mp3_*`; `auto` gives mp3_44100_128 on v1 models and mp3_48000_192 on v2 models). Body: `prompt` XOR `composition_plan`; `music_length_ms` 3000..600000 only with `prompt`; `force_instrumental` only with `prompt`; `seed` only with `composition_plan`; explicit `model_id`. |

The helpers write MP3 only (`native.mp3`, `music.mp3`), so they refuse other output formats. The music
spec is checked against an allow-list of fields: `length_ms` instead of `music_length_ms` is rejected before any paid call.

## Preflight receipt and the professional-voice gate

`provider.py preflight` is read-only and writes the receipt that `tts` consumes. `pvc_compatibility_observed` is
`true` only when the API itself says the model serves the voice (`serves_pro_voices` and a `fine_tuned` state or a
`high_quality_base_model_ids` entry), `"owner_confirmed"` when the run used `--confirm-pvc-compatible`, otherwise `null`
(unknown). `tts` refuses a professional voice unless the field is `true` or `"owner_confirmed"`.

creator's professional voice on the v4 models is the known case that needs the flag: it is not fine-tuned for v4
(`can_be_finetuned=false`), yet the request returns 200 and the voice is built from its samples (checked 29.09.2026,
see SKILL.md and `v4-russian-stress-and-tempo.md`). Pass `--confirm-pvc-compatible` for that pairing; the decision is
recorded in the receipt. Style and speaker boost are not offered by v4, so settings carry only `stability`
(and `similarity_boost` if wanted); `speed` is silently ignored by v4.

Live check, 15.10.2026 (read-only preflight, no credits spent): for the owner's professional voice on `eleven_v4` the API answered
`can_do_text_to_speech: true`, `can_use_style: false`, `can_use_speaker_boost: false`, `serves_pro_voices: false`,
`maximum_text_length_per_request: 10000`, voice category `professional`, so `pvc_compatibility_observed` came out `null` and
`tts` needs the owner flag today. Re-run the preflight before relying on this: the account and the models change.

## Single use, unknown outcomes, failures

- Output folders must not exist; `attempt.json` is written BEFORE the request (`pending_unknown`, `automatic_retry_allowed: false`)
  and updated to `completed` with the audio SHA-256. Every check that can fail runs before the folder is created.
- A timeout or connection error is an UNKNOWN outcome: look at the account's history, then decide on a new, separately
  authorized attempt. A paid response that cannot be parsed is kept as `response.raw` (status `response_unparsed`).
- HTTP errors print the status and a 300-character excerpt of the body with the key masked. Never retry automatically. Redirects are refused, so the key header cannot be forwarded to another host.
- Offline steps (`alignment_audio.py`) create their folder only after the inputs validated; `finish` may leave its folder
  when the audio is shorter than the spoken text. Use a new folder name for the next run.

## Recipe observed in earlier projects (valid only if currently available)

Eleven v4 on a pre-checked professional voice, language `ru`, `stability` 0.5, seed 1000, `mp3_44100_192`; one local
`atempo` of 1.06 for an invitation and 1.08 for an educational post; no tags, SSML or provider speed. Tempo is applied
once and word times are divided by the same factor. A terminal-period padding of about 70 ms beyond the finished WAV
was bounded; any spoken character past the end fails instead, so fix the generation rather than trim speech.

CTA stitch: an approved 71.64 s body was kept sample-exact and an 8.8 s tail (voice offset 0.48 s) was appended, with
ElevenLabs Music (not Suno) under it. Transferable plan; music offset and gain below are example values that need a
measurement of the actual music origin, not recovered settings:

```json
{"body_seconds": 71.64, "cta_seconds": 8.8, "voice_offset": 0.48, "voice_gain_db": 3,
 "music": "music-48k-stereo.wav", "music_offset": 33.64, "music_gain_db": -14,
 "duck": [[0, 1], [0.22, 0.6], [0.48, 0.53], [7.55, 0.53], [7.85, 0.66], [8.8, 0]],
 "foley": [{"source": "paper.wav", "at": 0.1, "gain_db": -12}]}
```

`python alignment_audio.py stitch --body approved.wav --voice cta.wav --plan plan.json --output-root new-mix`.
All WAVs must be 48 kHz stereo PCM16 (convert explicitly first). Times are seconds, gains dB, the duck envelope is
ordered non-negative `[time, gain]` points; music and foley paths resolve relative to `plan.json`. The body is kept
frame for frame, out-of-range foley and peaks of 0.96 or more fail, nothing is clipped, normalised or truncated.
Listen to the join: a bit-identical body does not validate the new mix.

Pronunciation repair (a case, not a rule): to fix one mispronounced word, listen around its native interval, regenerate the whole phrase in context
with the same confirmed voice and model (a new paid attempt needs its own authorization), insert it with a short
crossfade, and compare the unaffected samples and the video duration before and after. The earlier acronym fix used a
patch of about 0.72 s; the length is fitted to the word, so measure it instead of copying it. These helpers do not
perform the splice: do it in the editing tool and verify it by ear.

## What the offline tests prove

`scripts/smoke_test.py` uses synthetic tones, a faked transport and no key: parser, mismatch, tempo, punctuation, body/tail/peak,
capability and professional-voice gates, key handling and redirect refusal, single-use state, music-spec rules, and the three CLI steps when
ffmpeg is present. Account access, pronunciation, likeness, music rights and editorial playback need the real account and
a human listening; report those boundaries plainly.
