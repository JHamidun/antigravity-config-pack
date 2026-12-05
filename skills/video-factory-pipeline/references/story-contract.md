# Narrative sidecar v1

`scripts/story.py` is an offline stdlib extension around the existing production contract. It does not write `production.json`, execute a model, authorize spending, infer a good story, or publish anything. `production.py` remains the only request/receipt/retry/budget ledger implementation. The extension is opt-in; legacy production commands remain unchanged.

**Prerequisites (loaded by path, no fallback):** `video-generation/scripts/production.py` (the ledger core) and, for episode 2 and later, `video-montage/scripts/review_gate.py` with `edl_render.py`. Without `production.py` the script stops at import with a file-not-found error; without the montage files, validation of episode 2 and later fails closed with the generic "Malformed or unreadable ... contract" message. Install the video-generation and video-montage updates first, or keep the fields by hand as described in [microdrama-workflow.md](microdrama-workflow.md). Story, production and review files belong in the project folder (for example `./video-jobs/<date>-<slug>/`), not under `~/.claude`: the core refuses writes to protected roots. `examples/story.synthetic.json` resolves its production file as `../../video-generation/examples/production.synthetic.json`, so it validates only after the video-generation update is installed.

## Commands

Run with isolated, no-bytecode Python. Paths below are project-local examples; invoke the script by its installed absolute path.

```text
python -I -S -B story.py init story.json --production production.json --author "Author identity"
python -I -S -B story.py validate story.json --mode draft
python -I -S -B story.py review-template story.json --out review-v1.json
python -I -S -B story.py validate story.json --mode ready --review review-v1.json
python -I -S -B story.py compile story.json --review review-v1.json --out plan-v1.json
python -I -S -B story.py compile story.json --review review-v1.json --job shot-02-video --out plan-shot-02.json
python -I -S -B story.py status story.json
python -I -S -B story.py memory-snapshot story.json --review review-v1.json --out episode-01-candidate.json
```

`init` requires an existing draft-valid production and creates an intentionally incomplete story. Outputs use the production core's protected-root, atomic-write and no-overwrite guards. `status` delegates to core resume and does not claim creative readiness. UNC paths and URL inputs are not supported. No command makes provider requests.

## Story shape

See `examples/story.synthetic.json` for a filled **draft**, not approved production evidence. Its existing synthetic production document is only an illustrative source. A real original film pins its actual script; an adaptation pins the supplied edition/source and its locator. Do not substitute the example document for the project's actual source.

| Field | Contract |
|---|---|
| `schema_version`, `project_id`, `production_path` | Version `1`, matching production project, local production file. Relative path is resolved from the story directory. |
| `author`, `mode` | Recorded author; `original` or `adaptation`. Original work still requires a source/script artifact at ready. |
| `anchors[]` | `{id, path, sha256, locator, excerpt?}`. Paths relative to story directory; bytes must match SHA-256. Locator is a recorded citation, not an automatically resolved page/scene claim. Optional excerpt must be an exact UTF-8 substring; no OCR/fuzzy repair. |
| `facts[]` | `{id, kind, statement, anchor_ids, reason}`. `kind=source` requires existing anchors; `invention` requires an explicit reason. Invented connective material is not presented as source fact. |
| `beats[]` | `{id, fact_ids, causes, choice, consequence}`. Nonempty facts/choice/consequence; incoming cause IDs form an acyclic graph. This checks structure, not dramatic persuasiveness. |
| `scenes[]` | `{id, beat_ids, location_id}`. Known location; all beats covered; every scene must have an included shot. |
| `shot_links[]` | `{shot_id, scene_id, beat_ids}`. Shot location matches scene; linked beats belong to that scene. Link order must equal included production shot order, so event ordering agrees with the core continuity traversal. |
| `omissions[]` | `{shot_id, reason}`. Every production shot occurs exactly once across links and omissions. Omitted shot jobs are excluded from default compile. |
| `constraints[]` | `{id, pointer, expected, reason}`. Exact JSON-value locks into creative production fields: cast, locations, voices, dialogue, shot fields or project aspect. Mutable generated/edit durations and containers containing them cannot be protected. |
| `events[]` | `{id, shot_id, at_s, description}`. Included shot, finite timestamp within planned duration. |
| `event_order[]` | `{before, after, reason}`. Known events; ordering uses shot-link position then timestamp. It does not parse free-text action directions or inspect footage. |
| `dialogue_exceptions[]` | `{dialogue_id, reason}`. Production lines occur exactly once among included shot dialogue IDs by default. Explicit reason permits omission/reprise; reviewer checks justification. |
| `episode` | `{id, sequence, before, after, state_changes, previous_snapshot}`. Sequence starts at `1`; state objects are nonempty at ready. |
| `episode.state_changes[]` | `{key, from, to, beat_id}`. Values match boundaries; every changed key has a causal beat. Keep each key in both states; use explicit `null` for not-yet-existing/removed values. |
| `episode.previous_snapshot` | `null` for episode 1; otherwise `{path, sha256}` referencing the immediately preceding independently approved snapshot. |

All collections are present even when empty. Draft validation permits unfinished authoring, not malformed IDs, broken constraints or causal cycles. Ready requires at least one anchor, fact, beat, scene and included shot. Exact word/plot fidelity and meaningful choice/consequence remain review obligations.

## Independent creative review

`review-template` only creates **pending** fields. A separate reviewer supplies observations; never fill these with invented approval to make a live run pass.

```json
{
  "schema_version": 1,
  "subject_sha256": "computed by review-template",
  "author": "recorded story author",
  "reviewer": "",
  "decision": "pending",
  "evidence": "",
  "checks": {
    "source_fidelity": {"status": "pending", "evidence": ""},
    "causality": {"status": "pending", "evidence": ""},
    "shot_coverage": {"status": "pending", "evidence": ""},
    "constraints_and_event_order": {"status": "pending", "evidence": ""},
    "episode_continuity": {"status": "pending", "evidence": ""}
  }
}
```

Ready requires `decision=approved`, each check `status=pass`, nonempty evidence and distinct author/reviewer labels. Labels/observations are attestations, not authenticated proof that two real people reviewed. No score threshold, camera taste, clip count or cinematic formula substitutes for this review.

The subject binds the entire story and production creative projection: project ID/profile/aspect, passports, dialogue, shots with only planned duration, and creative job inputs. Receipts, cost ledger, generated duration, edit trims, capabilities and billing do not change the subject. Source/reference file bytes are checked separately against declared hashes, including voice references. Changed source, references, creative content or story invalidate readiness or review. Reference byte checks do not prove MIME, identity or visual quality.

## Compile and revisions

Creative ready is not execution ready. Compile subsequently calls unchanged `production.make_plan`; missing live capability, unapproved passports, unsupported duration, exhausted budget and unknown submission retain core behavior. Default selection includes jobs for included shots plus non-shot production jobs. Standalone voice jobs with only cut lines are excluded; a mixed kept/cut voice job blocks compile and must be split explicitly, never silently truncated. Other non-shot production jobs remain included. Use repeated `--job` to narrow an authorized wave. It is not a dependency scheduler.

The returned plan keeps all original requests/hashes and adds only top-level `story_binding`. Existing `production.record` accepts it. The binding is audit metadata, not a server signature or a mandatory gate for direct legacy core calls. The extension never modifies receipts, costs or request signatures, and has no second execution ledger. Execution must still record/reconcile through the core.

After any receipt, core generation inputs are immutable, including failed attempts. A changed prompt/reference needs a **new shot/job revision ID** and, when changed, new passport/dialogue IDs; preserve the old objects/receipts. Link the new shot and record an explicit omission reason for the old one. Re-review the changed creative projection. Same-input transport retry remains core retry authorization; unknown outcome remains reconcile, never a new submission.

Core budget exposure can still reserve an unused retry for an older failed job. Do not delete history or silently release it; respect the conservative budget gate. Per-job attempt ceilings do not constitute a cross-revision retry cap. The production owner must bound the revision family and total spend; automated family-limit enforcement is not implemented here.

## Episode memory is not automatic canon

`memory-snapshot` always exports `status=candidate`, `final_qa_pending=true`, `final_artifact=null`, `final_review=null` and pending approval. This is authored planned state, not evidence that the finished film depicted it. The command never promotes it.

An approved previous snapshot must additionally have matching project and preceding sequence, exact `after == next.before`, `schema_version=1`, `status=approved`, `final_qa_pending=false`, recorded `author`, and independent `approval={decision:approved, reviewer, evidence, subject_sha256}`. It must bind `final_artifact={path,sha256}` and `final_review={path,sha256}`; these paths resolve from the snapshot directory. Both local files are hash-verified, then the existing montage `review_gate.verify` probes the actual final and verifies its SHA, full watched/listened coverage and mandatory AV checks. Missing/failing evidence blocks the next episode. Status flags alone cannot pass.

After actual reconciliation of the final film with authored end-state, a separate reviewer records `approval.subject_sha256 = promotion_subject_hash(snapshot)`. This canonical projection binds schema, project, episode ID/sequence, author, before/after state, creative subject/review hashes, previous snapshot, final artifact/review bindings, status and final-QA flag, excluding approval itself. Editing end-state and merely refreshing the outer file hash cannot reuse an old approval. The helper only computes a hash: it does not make a decision, approve anything, or provide cryptographic reviewer authentication. There is no auto-promotion command.

Promotion still needs a separate observed decision connecting narrative end-state to the final film. The script checks recorded evidence and invokes the AV receipt gate; it cannot independently prove factual content from video or authenticate a reviewer. An approved historical snapshot must remain immutable; changed film/review bytes invalidate its reuse.

## Deliberately outside v1

No LLM story writer, provider adapter, hidden server template, shot-to-EDL compiler, take selector, reference role/capacity mapper, camera-interval solver, subtitle/OCR text coverage checker, automatic source interpretation or memory promotion. Editing uses existing montage tooling; final technical and full AV gates remain separate. A passing creative sidecar is not an approved final episode.
