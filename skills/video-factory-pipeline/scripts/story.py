#!/usr/bin/env python3
"""Offline narrative sidecar. Provider execution and accounting belong to production.py."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys

CORE_PATH = Path(__file__).resolve().parents[2] / "video-generation" / "scripts" / "production.py"
SPEC = importlib.util.spec_from_file_location("video_production_core", CORE_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Local production core loader is unavailable")
core = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(core)
CHECKS = ("source_fidelity", "causality", "shot_coverage", "constraints_and_event_order", "episode_continuity")
COLLECTIONS = ("anchors", "facts", "beats", "scenes", "shot_links", "omissions", "constraints", "events", "event_order", "dialogue_exceptions")


def text(value):
    return isinstance(value, str) and bool(value.strip())


def resolve(base, value):
    if not text(value):
        raise core.ContractError("A nonempty local path is required")
    if value.startswith(("//", "\\\\")) or "://" in value:
        raise core.ContractError("Only local filesystem paths are supported")
    path = Path(value)
    return path if path.is_absolute() else Path(base) / path


def context(story_path):
    story_path = resolve(Path.cwd(), str(story_path)).resolve()
    story = core.load(story_path)
    if not isinstance(story, dict):
        raise core.ContractError("Story must be an object")
    production_path = resolve(story_path.parent, story.get("production_path")).resolve()
    production = core.load(production_path)
    return story, production, story_path.parent, production_path


def creative_projection(production):
    result = {key: copy.deepcopy(production.get(key, [])) for key in ("cast", "locations", "voices", "dialogue", "shots")}
    result["project"] = {key: production.get("project", {}).get(key) for key in ("id", "profile", "aspect")}
    for shot in result["shots"]:
        shot["durations"] = {"planned_s": shot.get("durations", {}).get("planned_s")}
    keys = ("id", "stage", "shot_id", "dialogue_ids", "prompt", "planned_duration_s", "references", "prompt_profile", "reference_bindings")
    result["jobs"] = [{key: copy.deepcopy(job[key]) for key in keys if key in job} for job in production.get("jobs", [])]
    return result


def subject_hash(story, production):
    return core.digest({"story": story, "creative_projection": creative_projection(production)})


def promotion_subject_hash(snapshot):
    keys = ("schema_version", "project_id", "episode_id", "episode_sequence", "author", "before", "after",
            "subject_sha256", "creative_review_sha256", "previous_snapshot", "final_artifact", "final_review", "status", "final_qa_pending")
    return core.digest({key: snapshot.get(key) for key in keys})


def pointer_value(production, pointer):
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise core.ContractError("Constraint requires a JSON pointer")
    parts = pointer[1:].split("/")
    if parts[0] not in {"cast", "locations", "voices", "dialogue", "shots"} and pointer != "/project/aspect":
        raise core.ContractError("Constraint must target creative production data")
    if any(part in {"generated_s", "edit_in_s", "edit_out_s"} for part in parts):
        raise core.ContractError("Constraint cannot target mutable execution/edit duration")
    if parts[0] == "shots" and (len(parts) < 3 or (parts[2] == "durations" and len(parts) < 4)):
        raise core.ContractError("Constraint container includes mutable execution/edit duration")
    value = production
    for part in parts:
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not part.isdigit() or (part != "0" and part.startswith("0")):
                raise core.ContractError("Invalid array index in constraint")
            value = value[int(part)]
        else:
            value = value[part]
    return value


def new_story(production_path, production, author=""):
    return {"schema_version": 1, "project_id": production["project"]["id"],
            "production_path": str(Path(production_path).resolve()), "author": author, "mode": "original",
            **{name: [] for name in COLLECTIONS},
            "episode": {"id": "episode-01", "sequence": 1, "before": {}, "after": {},
                        "state_changes": [], "previous_snapshot": None}}


def review_template(story, production):
    return {"schema_version": 1, "subject_sha256": subject_hash(story, production),
            "author": story.get("author", ""), "reviewer": "", "decision": "pending", "evidence": "",
            "checks": {name: {"status": "pending", "evidence": ""} for name in CHECKS},
            "meaning": "Creative review only; no automatic semantic or audiovisual approval."}


def verify_final(final, review):
    scripts = CORE_PATH.parents[2] / "video-montage" / "scripts"
    previous = sys.modules.get("edl_render")
    try:
        loaded = {}
        for name in ("edl_render", "review_gate"):
            spec = importlib.util.spec_from_file_location(name, scripts / (name + ".py"))
            if spec is None or spec.loader is None:
                raise core.ContractError("Local montage reviewer is unavailable")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            loaded[name] = module
            if name == "edl_render":
                sys.modules[name] = module
        return loaded["review_gate"].verify(final, review)
    finally:
        if previous is None:
            sys.modules.pop("edl_render", None)
        else:
            sys.modules["edl_render"] = previous


def _validate(story, production, base, production_base, ready, review):
    errors = []
    if not isinstance(story, dict) or type(story.get("schema_version")) is not int or story.get("schema_version") != 1:
        return ["Story schema_version must be 1"]
    if story.get("mode") not in {"original", "adaptation"}:
        errors.append("mode must be original or adaptation")
    if not text(story.get("production_path")):
        errors.append("production_path is required")
    if not isinstance(story.get("author"), str):
        errors.append("author must be a string")
    for name in COLLECTIONS:
        if not isinstance(story.get(name), list) or any(not isinstance(item, dict) for item in story[name]):
            errors.append(name + " must be an array of objects")
    if errors:
        return errors
    errors.extend(core.validate(production, "draft", production_base))
    if errors:
        return errors
    if story.get("project_id") != production["project"]["id"]:
        errors.append("Story belongs to another production")
    indexes = {}
    for name in ("anchors", "facts", "beats", "scenes", "constraints", "events"):
        values = story[name]
        if any(not text(item.get("id")) for item in values):
            errors.append(name + ": nonempty IDs required")
            continue
        indexes[name] = {item["id"]: item for item in values}
        if len(indexes[name]) != len(values):
            errors.append(name + ": duplicate IDs")
    if errors:
        return errors

    def references(ids, known, label, nonempty=True):
        if not isinstance(ids, list) or (nonempty and not ids) or any(not text(i) for i in ids):
            errors.append(label + ": expected " + ("nonempty " if nonempty else "") + "ID list")
        elif len(set(ids)) != len(ids) or not set(ids) <= set(known):
            errors.append(label + ": duplicate or missing ID")

    for anchor in story["anchors"]:
        if not all(text(anchor.get(key)) for key in ("path", "sha256", "locator")):
            errors.append(anchor["id"] + ": source path/hash/locator required")
        elif ready:
            resolve(base, anchor["path"])
            problem = core.artifact_error(anchor, base)
            if problem:
                errors.append(problem)
            elif anchor.get("excerpt") is not None:
                excerpt = anchor["excerpt"]
                if not text(excerpt) or excerpt not in resolve(base, anchor["path"]).read_bytes().decode("utf-8-sig"):
                    errors.append(anchor["id"] + ": exact source excerpt not found")
    for fact in story["facts"]:
        if fact.get("kind") not in {"source", "invention"} or not text(fact.get("statement")):
            errors.append(fact["id"] + ": fact kind/statement required")
        references(fact.get("anchor_ids"), indexes["anchors"], fact["id"], fact.get("kind") == "source")
        if fact.get("kind") == "invention" and not text(fact.get("reason")):
            errors.append(fact["id"] + ": invention needs an explicit reason")
    for beat in story["beats"]:
        references(beat.get("fact_ids"), indexes["facts"], beat["id"])
        references(beat.get("causes"), indexes["beats"], beat["id"], False)
        if not text(beat.get("choice")) or not text(beat.get("consequence")):
            errors.append(beat["id"] + ": choice and consequence are required")
    if not errors:
        pending = {key: set(value["causes"]) for key, value in indexes["beats"].items()}
        while pending:
            roots = {key for key, causes in pending.items() if not causes}
            if not roots:
                errors.append("Causal beat graph contains a cycle")
                break
            pending = {key: causes - roots for key, causes in pending.items() if key not in roots}
    shots = core.index(production, "shots")
    locations = core.index(production, "locations")
    scene_beats, linked_beats = set(), set()
    for scene in story["scenes"]:
        references(scene.get("beat_ids"), indexes["beats"], scene["id"])
        if isinstance(scene.get("beat_ids"), list) and all(text(i) for i in scene["beat_ids"]):
            scene_beats.update(scene["beat_ids"])
        if scene.get("location_id") not in locations:
            errors.append(scene["id"] + ": missing location")
    linked, omitted = [], []
    for link in story["shot_links"]:
        sid = link.get("shot_id")
        scene = indexes["scenes"].get(link.get("scene_id"))
        if not text(sid) or sid not in shots or not scene:
            errors.append("shot_links: missing shot or scene ID")
            continue
        linked.append(sid)
        references(link.get("beat_ids"), scene.get("beat_ids", []), sid)
        if isinstance(link.get("beat_ids"), list) and all(text(i) for i in link["beat_ids"]):
            linked_beats.update(link["beat_ids"])
        if shots[sid]["location_id"] != scene["location_id"]:
            errors.append(sid + ": scene and shot locations differ")
    for omission in story["omissions"]:
        sid = omission.get("shot_id")
        if not text(sid) or sid not in shots or not text(omission.get("reason")):
            errors.append("omissions: known shot ID and reason required")
        else:
            omitted.append(sid)
    if len(set(linked + omitted)) != len(linked + omitted):
        errors.append("Shot is linked/omitted more than once")
    if ready and set(linked + omitted) != set(shots):
        errors.append("Every production shot needs a link or an explicit omission reason")
    if ready and linked != [sid for sid in shots if sid in linked]:
        errors.append("shot_links must match included production shot order")
    if ready and (scene_beats != set(indexes["beats"]) or linked_beats != set(indexes["beats"])):
        errors.append("Every causal beat must be covered by scenes and included shots")
    if ready and {link.get("scene_id") for link in story["shot_links"]} != set(indexes["scenes"]):
        errors.append("Every scene must have an included shot")
    for constraint in story["constraints"]:
        if "expected" not in constraint or not text(constraint.get("reason")):
            errors.append(constraint["id"] + ": expected value and reason required")
            continue
        try:
            if core.digest(pointer_value(production, constraint.get("pointer"))) != core.digest(constraint["expected"]):
                errors.append(constraint["id"] + ": protected constraint changed")
        except (KeyError, IndexError, TypeError, ValueError):
            errors.append(constraint["id"] + ": invalid creative production pointer")
    positions = {}
    for event in story["events"]:
        sid, time = event.get("shot_id"), event.get("at_s")
        if sid not in linked or not core.number(time) or not 0 <= time <= shots[sid]["durations"]["planned_s"] or not text(event.get("description")):
            errors.append(event["id"] + ": event requires included shot, bounded time and description")
        else:
            positions[event["id"]] = (linked.index(sid), time)
    for order in story["event_order"]:
        before, after = order.get("before"), order.get("after")
        if before not in positions or after not in positions or not text(order.get("reason")):
            errors.append("event_order: known event IDs and reason required")
        elif positions[before] >= positions[after]:
            errors.append("Required event order is violated")
    exceptions = {}
    lines = core.index(production, "dialogue")
    for item in story["dialogue_exceptions"]:
        line = item.get("dialogue_id")
        if line not in lines or line in exceptions or not text(item.get("reason")):
            errors.append("dialogue_exceptions: unique known dialogue ID and reason required")
        else:
            exceptions[line] = item["reason"]
    if ready:
        for line in lines:
            count = sum(shots[sid]["dialogue_ids"].count(line) for sid in linked)
            if count != 1 and line not in exceptions:
                errors.append(line + ": dialogue must appear exactly once or have an explicit exception")
    episode = story.get("episode")
    if not isinstance(episode, dict) or not text(episode.get("id")) or type(episode.get("sequence")) is not int or episode["sequence"] < 1:
        errors.append("episode requires an ID and positive integer sequence")
    elif not all(isinstance(episode.get(key), dict) for key in ("before", "after")) or not isinstance(episode.get("state_changes"), list):
        errors.append("episode requires before/after objects and state_changes array")
    else:
        for change in episode["state_changes"]:
            if not isinstance(change, dict) or not text(change.get("key")) or change["key"] not in episode["before"] or "from" not in change or "to" not in change or change.get("beat_id") not in indexes["beats"]:
                errors.append("Malformed episode state change")
            elif core.digest(change["from"]) != core.digest(episode["before"][change["key"]]) or core.digest(change["to"]) != core.digest(episode["after"].get(change["key"])):
                errors.append("Episode state change disagrees with boundary values")
        for key in episode["before"].keys() | episode["after"].keys():
            old, new = episode["before"].get(key), episode["after"].get(key)
            if key not in episode["before"] or key not in episode["after"]:
                errors.append("Episode state key must exist before and after: " + key)
            elif core.digest(old) != core.digest(new) and not any(isinstance(c, dict) and c.get("key") == key and c.get("from") == old and c.get("to") == new and c.get("beat_id") in indexes["beats"] for c in episode["state_changes"]):
                errors.append("Episode state change lacks a causal beat: " + key)
        previous = episode.get("previous_snapshot")
        if episode["sequence"] == 1 and previous is not None:
            errors.append("First episode cannot declare a previous snapshot")
        if episode["sequence"] > 1 and not isinstance(previous, dict):
            errors.append("Later episode requires a previous approved snapshot path/hash")
        elif previous is not None and ready:
            resolve(base, previous.get("path"))
            problem = core.artifact_error(previous, base)
            if problem:
                errors.append(problem)
            else:
                snapshot_path = resolve(base, previous["path"])
                snapshot = core.load(snapshot_path)
                approval = snapshot.get("approval", {})
                if type(snapshot.get("schema_version")) is not int or snapshot.get("schema_version") != 1 or snapshot.get("status") != "approved" or snapshot.get("final_qa_pending") is not False or snapshot.get("project_id") != story["project_id"] or snapshot.get("episode_sequence") != episode["sequence"] - 1 or core.digest(snapshot.get("after")) != core.digest(episode["before"]):
                    errors.append("Previous approved snapshot does not match episode boundary")
                if approval.get("decision") != "approved" or not text(approval.get("reviewer")) or not text(approval.get("evidence")) or not text(snapshot.get("author")) or approval.get("reviewer", "").strip().casefold() == snapshot.get("author", "").strip().casefold():
                    errors.append("Previous snapshot has no recorded independent approval")
                if approval.get("subject_sha256") != promotion_subject_hash(snapshot):
                    errors.append("Previous snapshot promotion approval is stale")
                final, av = snapshot.get("final_artifact"), snapshot.get("final_review")
                problems = []
                for artifact in (final, av):
                    if isinstance(artifact, dict):
                        resolve(snapshot_path.parent, artifact.get("path"))
                    problems.append(core.artifact_error(artifact, snapshot_path.parent))
                if any(problems):
                    errors.append("Previous snapshot final artifact/review is missing or hash-invalid")
                else:
                    final_path = resolve(snapshot_path.parent, final["path"])
                    av_review = core.load(resolve(snapshot_path.parent, av["path"]))
                    if verify_final(final_path, av_review):
                        errors.append("Previous snapshot final audiovisual review did not pass")
        if ready and (not episode["before"] or not episode["after"]):
            errors.append("Ready episode requires explicit before/after state")
    if ready:
        if not text(story.get("author")):
            errors.append("Ready story requires author identity")
        for name in ("anchors", "facts", "beats", "scenes", "shot_links"):
            if not story[name]:
                errors.append("Ready story requires " + name)
        for name in ("cast", "locations", "voices", "jobs"):
            for item in production[name]:
                refs = item.get("references", [])
                if not isinstance(refs, list):
                    errors.append(item["id"] + ": references must be an array")
                    continue
                for ref in refs:
                    if isinstance(ref, dict):
                        resolve(production_base, ref.get("path"))
                    problem = core.artifact_error(ref, production_base)
                    if problem:
                        errors.append(problem)
        if not isinstance(review, dict):
            errors.append("Independent creative review is required")
        else:
            if type(review.get("schema_version")) is not int or review.get("schema_version") != 1 or review.get("subject_sha256") != subject_hash(story, production):
                errors.append("Creative review is stale or bound to another subject")
            if review.get("author") != story.get("author") or not text(review.get("reviewer")) or review["reviewer"].strip().casefold() == story["author"].strip().casefold():
                errors.append("Creative author and reviewer must be distinct recorded identities")
            if review.get("decision") != "approved" or not text(review.get("evidence")):
                errors.append("Creative review decision/evidence is pending or rejected")
            for name in CHECKS:
                check = review.get("checks", {}).get(name, {})
                if check.get("status") != "pass" or not text(check.get("evidence")):
                    errors.append("Unresolved creative review check: " + name)
    return errors


def validate(story, production, base=".", production_base=".", mode="draft", review=None):
    if mode not in {"draft", "ready"}:
        return ["Unknown story validation mode"]
    try:
        return _validate(story, production, base, production_base, mode == "ready", review)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OverflowError, ImportError):
        return ["Malformed or unreadable narrative/production/review contract; no execution"]


def compile_plan(story, production, base, production_base, review, selected=None):
    errors = validate(story, production, base, production_base, "ready", review)
    if errors:
        raise core.ContractError("\n".join(errors))
    included = {link["shot_id"] for link in story["shot_links"]}
    lines = {line for shot in production["shots"] if shot["id"] in included for line in shot["dialogue_ids"]}
    allowed = set()
    for job in production["jobs"]:
        if job.get("shot_id") and job["shot_id"] not in included:
            continue
        if job["stage"] == "voice" and not job.get("shot_id"):
            spoken = set(job.get("dialogue_ids", []))
            if not spoken & lines:
                continue
            if not spoken <= lines:
                raise core.ContractError(job["id"] + ": mixed included/omitted dialogue; split the voice job explicitly")
        allowed.add(job["id"])
    if selected and not set(selected) <= allowed:
        raise core.ContractError("Selected job is unknown or targets an omitted shot")
    selected = selected or sorted(allowed)
    if not selected:
        raise core.ContractError("No included production jobs")
    plan = core.make_plan(production, production_base, selected=selected)
    plan["story_binding"] = {"schema_version": 1, "subject_sha256": subject_hash(story, production),
                             "review_sha256": core.digest(review), "episode_id": story["episode"]["id"],
                             "meaning": "Creative review only; generated output still requires technical and full audiovisual QA."}
    return plan


def memory_candidate(story, production, review):
    episode = story["episode"]
    return {"schema_version": 1, "status": "candidate", "final_qa_pending": True, "project_id": story["project_id"],
            "author": story["author"], "final_artifact": None, "final_review": None,
            "episode_id": episode["id"], "episode_sequence": episode["sequence"],
            "subject_sha256": subject_hash(story, production), "creative_review_sha256": core.digest(review),
            "before": copy.deepcopy(episode["before"]), "after": copy.deepcopy(episode["after"]),
            "previous_snapshot": copy.deepcopy(episode["previous_snapshot"]),
            "approval": {"decision": "pending", "reviewer": "", "evidence": "", "subject_sha256": None},
            "meaning": "Authored candidate, not observed episode canon. Final render, full AV review and independent promotion remain required."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("init"); cmd.add_argument("story"); cmd.add_argument("--production", required=True); cmd.add_argument("--author", default="")
    cmd = sub.add_parser("validate"); cmd.add_argument("story"); cmd.add_argument("--mode", choices=("draft", "ready"), default="draft"); cmd.add_argument("--review")
    cmd = sub.add_parser("review-template"); cmd.add_argument("story"); cmd.add_argument("--out", required=True)
    cmd = sub.add_parser("compile"); cmd.add_argument("story"); cmd.add_argument("--review", required=True); cmd.add_argument("--out", required=True); cmd.add_argument("--job", action="append")
    cmd = sub.add_parser("status"); cmd.add_argument("story")
    cmd = sub.add_parser("memory-snapshot"); cmd.add_argument("story"); cmd.add_argument("--review", required=True); cmd.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        for name in ("story", "production", "review", "out"):
            if getattr(args, name, None):
                resolve(Path.cwd(), getattr(args, name))
        if args.command == "init":
            production = core.load(args.production)
            errors = core.validate(production, "draft", Path(args.production).resolve().parent)
            if errors:
                raise core.ContractError("\n".join(errors))
            core.atomic_write(args.story, new_story(args.production, production, args.author))
            result = {"created": str(Path(args.story).resolve()), "ready": False, "execution": "NOT_EXECUTED"}
        else:
            story, production, base, production_path = context(args.story)
            review = core.load(args.review) if getattr(args, "review", None) else None
            mode = args.mode if args.command == "validate" else "ready" if args.command in {"compile", "memory-snapshot"} else "draft"
            errors = validate(story, production, base, production_path.parent, mode, review)
            if args.command == "validate":
                print(json.dumps({"valid": not errors, "mode": mode, "creative_only": True, "errors": errors}, ensure_ascii=False, indent=2))
                return 1 if errors else 0
            if errors:
                raise core.ContractError("\n".join(errors))
            if args.command == "review-template":
                result = review_template(story, production)
            elif args.command == "compile":
                result = compile_plan(story, production, base, production_path.parent, review, args.job)
            elif args.command == "memory-snapshot":
                result = memory_candidate(story, production, review)
            else:
                result = {"production": core.resume(production), "subject_sha256": subject_hash(story, production), "creative_ready": None}
            if getattr(args, "out", None):
                core.atomic_write(args.out, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OverflowError, ImportError) as error:
        message = str(error) if isinstance(error, core.ContractError) else "Malformed or unreadable input; no execution"
        print(json.dumps({"error": message, "executed": False}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        configure = getattr(stream, "reconfigure", None)
        if callable(configure):
            configure(encoding="utf-8")
    raise SystemExit(main())
