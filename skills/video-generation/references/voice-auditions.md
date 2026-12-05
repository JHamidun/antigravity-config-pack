> Опция журнала `scripts/production.py` (см. `production-ledger.md`). Источник: Codex-пакет от 13.10.2026, текст ниже — оригинал без правок. Аудиция голоса — короткая проба ещё не одобренного дизайна голоса; она не создаёт утверждённый голос и не доказывает, что провайдер держит тембр между шотами. Только вымышленные персонажи.

# Explicit voice-design audition

An audition tests an unobserved voice design. It is not an approved recurring voice, a final narrative shot, or evidence that a provider can preserve timbre across shots. No voice is auto-approved and no identity is fabricated.

## Opt-in fields

- Job: `purpose="voice_audition"`, `stage="voice"` or `"video"`, `max_attempts=1`.
- Duration: `0 < duration <= 15` seconds; video uses shot `durations.planned_s`, standalone voice uses `job.planned_duration_s`. The provider's actual supported duration is still checked separately; the audition limit does not add model capabilities.
- Video: a separate shot ID with `shot.purpose="voice_audition"`. Do not label a final production shot as an audition just to pass the gate.
- Dialogue: explicit existing dialogue IDs with exact text, speaker and matching passport.
- Every involved actor: `identity_kind="fictional"`, `impersonation=false` (boolean). This is an explicit author declaration, not automated verification of a real person's identity or consent.
- Voice passport: `approved=false`, `design_only=true`, nonempty `provider`, `model`, `delivery_prompt`, plus `settings` object. Preserve a complete intentional voice design in the prompt/settings.
- `voice_id` and `consistency_evidence` are not required for this first audition. Omit them when unobserved; do not invent a provider voice ID or an audible-approval claim.

Video still requires approved visual passports and real references, cinematic sections, location geometry, exact request bindings, current capability proof and normal budget rules. An audition cannot bypass paid approval, Included proof, model/aspect/duration limits, or receipt remote-identity requirements. The native-image identity exception does not apply to voice/video.

## Execution and observations

Use core `compile --job AUDITION_JOB --out UNIQUE_PLAN` for this separate look-development wave. The request exposes `purpose=voice_audition`; the job purpose and full voice design are included in frozen generation inputs. Submit once through the already authorized route and record/reconcile using the original plan and actual provider identity.

A succeeded audition retains `quality_status=unreviewed_output_not_release` and adds `usage_restriction=voice_audition_only`. Its output is a candidate for actual listening/analysis, not an approved voice asset or final film. Actual duration mismatches remain recorded evidence, not silent acceptance of requested duration.

Ordinary jobs reject design-only voices even if somebody sets `approved=true`. Ordinary jobs cannot target an audition-purpose shot. After any receipt, changing that job/shot/voice into production invalidates the frozen payload. Preserve the audition and its receipts; future production changes need new appropriate job/shot/passport/cast revision IDs rather than mutation of frozen objects.

Audition success does not modify `approved`, `design_only`, `voice_id` or consistency evidence. There is no promotion command. Listen to the actual sample first, decide whether the provider has a usable recurring-voice mechanism or a separate TTS route is needed, then design an explicitly observed approval contract. Ordinary production voice gates remain unchanged apart from rejecting design-only passports.

An unknown/submitted audition is reconcile-only. A failed attempt exhausts this audition job; no retry authorization can turn its max_attempts into more than one. A new explicitly authorized audition revision is separate and remains subject to the production owner's total revision/queue budget.

Keep audition shots outside final narrative coverage using explicit omissions. The montage renderer accepts local media independently and does not inspect production receipts; the production owner/reviewer must not put audition-only output into the final EDL as if it were an approved take. Final full-duration AV review remains mandatory and unchanged.
