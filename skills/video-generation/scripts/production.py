#!/usr/bin/env python3
"""Offline production contracts. This program never submits provider requests."""
import argparse
import copy
import hashlib
import json
import math
import os
import re
import stat
from pathlib import Path
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone

VERSION = 1
STAGES = {"image", "video", "voice", "music", "sfx", "qa", "edit"}
MODES = {"native_tool", "native_api", "unlimited_ui", "local"}
STATUSES = {"submitted", "unknown", "succeeded", "failed", "cancelled"}
PROMPT_FIELDS = ("scene_context", "first_frame", "format_mode", "optics", "camera",
                 "action_timing", "physics", "sound", "music_policy", "style", "quality", "constraints")


class ContractError(ValueError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def timestamp(text):
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("timezone is required")
    return value


def number(value):
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:
        return False


def load(path):
    with Path(path).open(encoding="utf-8-sig") as f:
        return json.load(f, parse_constant=lambda s: (_ for _ in ()).throw(ContractError("Non-finite JSON number")))


def guard_write(path):
    """Resolve and reject canonical or reparse writes before creating anything."""
    path = Path(path).absolute()
    resolved = path.resolve()
    home = Path.home()
    protected = [home / name for name in (".claude", ".agents", ".brain", "_casebook")]
    protected_file = home / "CLAUDE.md"
    def under(candidate, parent):
        candidate, parent = os.path.normcase(str(candidate)), os.path.normcase(str(parent))
        try:
            return os.path.commonpath([candidate, parent]) == parent
        except ValueError:
            return False
    if any(under(candidate, root) for candidate in (path, resolved)
           for root in protected + [r.resolve() for r in protected]):
        raise ContractError("Writes to protected canonical roots are forbidden")
    if any(os.path.normcase(str(candidate)) == os.path.normcase(str(protected_file.resolve())) for candidate in (path, resolved)):
        raise ContractError("Writes to protected CLAUDE.md are forbidden")
    for ancestor in (path, *path.parents):
        try:
            s = ancestor.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
            raise ContractError("Writes through symlinks/junctions/reparse points are forbidden")
    return resolved


def atomic_write(path, value, overwrite=False):
    path = guard_write(path)
    if path.exists() and not overwrite:
        raise ContractError("Refusing to overwrite an existing output file")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    fd, temp = tempfile.mkstemp(prefix=".production-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        guard_write(path)
        if path.exists() and not overwrite:
            raise ContractError("Output appeared during write; refusing overwrite")
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


@contextmanager
def writer_lock(path):
    """Fail closed; a crashed writer's lock requires explicit local reconciliation."""
    path = guard_write(path)
    lock = guard_write(Path(str(path) + ".lock"))
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise ContractError("Production writer lock exists; reconcile it before retrying") from None
    try:
        os.write(fd, str(os.getpid()).encode("ascii"))
        yield
    finally:
        os.close(fd)
        lock.unlink()


def new_project(profile="microdrama", project_id="new-film"):
    return {
        "schema_version": VERSION,
        "project": {"id": project_id, "profile": profile, "title": "Untitled", "aspect": "9:16",
                    "created_at": now_iso(), "cancelled": False, "bible_path": "production/cast/story-bible.json"},
        "cast": [], "locations": [], "voices": [], "dialogue": [], "shots": [], "jobs": [],
        "capabilities": [], "budget": {"approved": False, "approval_evidence": "", "limits": {}},
        "receipts": [], "cost_ledger": [], "edit_manifest": None, "qa_receipts": []}


def index(doc, key):
    return {item["id"]: item for item in doc[key]}


def artifact_error(item, base):
    if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not item.get("sha256"):
        return "artifact requires path and sha256"
    path = Path(item["path"])
    path = path if path.is_absolute() else Path(base) / path
    if not path.is_file():
        return "artifact file is missing: " + str(path)
    if file_hash(path) != item["sha256"]:
        return "artifact hash mismatch: " + str(path)
    return None


def native_evidence_document(artifact, base):
    """Verify the exact bytes parsed, not a separately re-read manifest."""
    if not isinstance(artifact, dict) or not isinstance(artifact.get("path"), str) or not artifact.get("sha256"):
        raise ContractError("Native evidence requires path and sha256")
    path = Path(artifact["path"])
    path = path if path.is_absolute() else Path(base) / path
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ContractError("Duplicate key in native evidence")
            result[key] = value
        return result
    try:
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != artifact["sha256"]:
            raise ContractError("Native evidence hash mismatch")
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys,
                           parse_constant=lambda _: (_ for _ in ()).throw(ContractError("Non-finite native evidence")))
    except (OSError, UnicodeError, ValueError, RecursionError) as error:
        raise ContractError("Native evidence missing, malformed or hash mismatch") from error
    if not isinstance(value, dict):
        raise ContractError("Native evidence must be an object")
    return value


def native_image_identity(doc, job, receipt, request, base):
    """Narrow identity exception; local evidence is not a provider signature."""
    opted_in = "remote_identity_unavailable" in receipt or "native_tool_evidence" in receipt
    evidence = None
    if opted_in:
        route, charge = job["route"], receipt.get("charge", {})
        cap = index(doc, "capabilities").get(route["capability_id"], {})
        billing, actual = cap.get("billing"), receipt.get("actual")
        if not isinstance(charge, dict) or not isinstance(billing, dict) or not isinstance(actual, dict):
            raise ContractError("Native receipt charge/billing/actual must be objects")
        if (receipt.get("remote_identity_unavailable") is not True or receipt.get("remote_identity_unknown")
                or receipt.get("provider_task_id") or receipt.get("provider_request_id")
                or job["stage"] != "image" or route["mode"] != "native_tool" or receipt.get("status") != "succeeded"
                or billing.get("kind") != "included" or job["estimate"]["max_amount"] != 0
                or charge.get("status") != "included" or charge.get("amount") != 0
                or charge.get("unit") != job["estimate"]["unit"]):
            raise ContractError("Native identity exception requires a succeeded included native_tool image without remote IDs")
        if (any(receipt.get(key) != request[key] for key in ("request_sha256", "idempotency_key"))
                or any(actual.get(key) != route[key] for key in ("provider", "model", "mode", "tool"))):
            raise ContractError("Native receipt binding/actual route differs from request")
        evidence = native_evidence_document(receipt.get("native_tool_evidence"), base)
        bindings = {"schema_version": 1, "kind": "native-tool-image-evidence", "project_id": doc["project"]["id"],
                    "job_id": job["id"], "attempt": request["attempt"], "request_sha256": request["request_sha256"],
                    "idempotency_key": request["idempotency_key"], "route": request["route"],
                    "remote_identity_unavailable": True, "outputs": receipt.get("outputs")}
        if digest({key: evidence.get(key) for key in bindings}) != digest(bindings):
            raise ContractError("Native evidence does not match exact request/route/outputs")
        outputs = receipt.get("outputs")
        if not isinstance(outputs, list) or not outputs:
            raise ContractError("Native evidence requires output artifacts")
        for artifact in [evidence.get("response_artifact"), *outputs]:
            problem = artifact_error(artifact, base)
            if problem:
                raise ContractError("Native evidence artifact invalid: " + problem)
    hashes = {output.get("sha256") for output in receipt.get("outputs", []) if isinstance(output, dict) and isinstance(output.get("sha256"), str)}
    for prior in doc["receipts"]:
        if (prior["job_id"], prior["attempt"]) == (receipt["job_id"], receipt["attempt"]):
            continue
        prior_job = index(doc, "jobs").get(prior["job_id"], {})
        if not (opted_in or prior.get("remote_identity_unavailable") is True
                or job.get("purpose") == "voice_audition" or prior_job.get("purpose") == "voice_audition"):
            continue
        prior_hashes = {output.get("sha256") for output in prior.get("outputs", []) if isinstance(output, dict) and isinstance(output.get("sha256"), str)}
        duplicate = bool(hashes & prior_hashes)
        if evidence is not None and prior.get("remote_identity_unavailable") is True:
            previous = native_evidence_document(prior.get("native_tool_evidence"), base)
            duplicate = duplicate or evidence["response_artifact"]["sha256"] == previous.get("response_artifact", {}).get("sha256")
            duplicate = duplicate or receipt["native_tool_evidence"]["sha256"] == prior["native_tool_evidence"]["sha256"]
        if duplicate:
            raise ContractError("Restricted evidence/output already attributed to another job/attempt; reuse as a reference")
    return opted_in


def latest_attempts(doc, job_id):
    result = {}
    for receipt in doc["receipts"]:
        if receipt["job_id"] == job_id:
            result[receipt["attempt"]] = receipt
    return result


def job_state(doc, job):
    attempts = latest_attempts(doc, job["id"])
    if not attempts:
        return "new", 1
    n = max(attempts)
    state = attempts[n]["status"]
    return state, n if state in {"submitted", "unknown", "succeeded", "cancelled"} else n + 1


def freeze_inputs(doc, job):
    """Only generation inputs are immutable; subsequent edit trims and QA may change."""
    shots = index(doc, "shots")
    shot = copy.deepcopy(shots.get(job.get("shot_id")))
    if shot:
        shot["durations"] = {"planned_s": shot["durations"]["planned_s"]}
    dialogue_ids = shot["dialogue_ids"] if shot else job.get("dialogue_ids", [])
    lines = [index(doc, "dialogue")[i] for i in dialogue_ids]
    cast_ids = set(shot["cast_ids"] if shot else []) | {line["speaker_id"] for line in lines}
    cast = [index(doc, "cast")[i] for i in sorted(cast_ids)]
    voice_ids = {c["voice_passport_id"] for c in cast if c.get("voice_passport_id")}
    stable_job = {k: v for k, v in job.items() if k != "retry_authorizations"}
    return {"project_id": doc["project"]["id"], "aspect": doc["project"]["aspect"], "job": stable_job,
            "shot": shot, "dialogue": lines, "cast": cast,
            "voices": [index(doc, "voices")[v] for v in sorted(voice_ids)],
            "location": index(doc, "locations").get(shot["location_id"]) if shot else None}


def ledger(doc):
    rows: dict = {}
    jobs = index(doc, "jobs")
    for receipt in doc["receipts"]:
        key = (receipt["job_id"], receipt["attempt"])
        charge = receipt["charge"]
        old = rows.get(key)
        if old and old["status"] == "confirmed" and charge["status"] != "confirmed":
            continue
        rows[key] = {"job_id": key[0], "attempt": key[1], "stage": jobs[key[0]]["stage"],
                     "status": charge["status"], "unit": charge["unit"], "amount": charge.get("amount"),
                     "evidence": charge["evidence"], "receipt_id": receipt["id"]}
    return list(rows.values())


def exposure(doc):
    totals: dict = {}
    jobs = index(doc, "jobs")
    for row in ledger(doc):
        estimate = jobs[row["job_id"]]["estimate"]
        amount = row["amount"] if row["status"] != "unknown" else estimate["max_amount"]
        totals[row["unit"]] = totals.get(row["unit"], 0) + amount
    for job in doc["jobs"]:
        state, attempt = job_state(doc, job)
        if state == "new" or (state == "failed" and attempt <= job["max_attempts"]):
            e = job["estimate"]
            totals[e["unit"]] = totals.get(e["unit"], 0) + e["max_amount"]
    return totals


def prompt_option_errors(frozen, base=None):
    """Opt-in bindings are structural evidence, never automatic visual approval."""
    job, shot = frozen["job"], frozen["shot"]
    if "prompt_profile" not in job and "reference_bindings" not in job:
        return []
    errors = []
    if "prompt_profile" in job and job["prompt_profile"] != "lean-v1":
        errors.append("unknown prompt_profile; only explicit lean-v1 is supported")
    if not shot:
        return errors + ["prompt profile/reference binding requires a shot"]
    if not isinstance(frozen["location"], dict):
        return errors + ["reference bindings require a known shot location"]
    bindings = job.get("reference_bindings")
    if not isinstance(bindings, list):
        return errors + ["reference_bindings must be an explicit list"]
    refs = list(job.get("references", []))
    for item in frozen["cast"] + [frozen["location"]]:
        refs.extend(item.get("references", []))
    active = {(r.get("path"), r.get("sha256")) for r in refs
              if isinstance(r, dict) and isinstance(r.get("path"), str) and isinstance(r.get("sha256"), str)}
    slots, bound, boundaries = set(), set(), set()
    roles = {"appearance": "Image", "spatial": "Image", "first_frame": "Image",
             "last_frame": "Image", "audio": "Audio", "motion": "Video"}
    fields = {"slot", "role", "description", "reference", "state_keys", "state_evidence"}
    for binding in bindings:
        if not isinstance(binding, dict) or set(binding) - fields:
            errors.append("reference_bindings entry has invalid or unknown fields")
            continue
        slot, role, ref = binding.get("slot"), binding.get("role"), binding.get("reference")
        if not isinstance(role, str) or role not in roles:
            errors.append("unknown reference binding role")
            continue
        if not isinstance(slot, str) or not re.fullmatch(roles[role] + r" [1-9][0-9]*", slot):
            errors.append("reference slot must match role and use Image/Audio/Video N")
            continue
        if slot in slots:
            errors.append("duplicate reference slot")
        slots.add(slot)
        if not isinstance(binding.get("description"), str) or not binding["description"].strip():
            errors.append("reference binding requires a descriptive direction")
        if (not isinstance(ref, dict) or not isinstance(ref.get("path"), str)
                or not isinstance(ref.get("sha256"), str)):
            errors.append("reference binding requires path and sha256")
            continue
        identity = (ref["path"], ref["sha256"])
        if identity not in active:
            errors.append("reference binding is not an active reference")
        if identity in bound:
            errors.append("duplicate reference media binding")
        bound.add(identity)
        if role not in {"first_frame", "last_frame"}:
            if "state_keys" in binding or "state_evidence" in binding:
                errors.append("only first_frame/last_frame state roles accept state evidence")
            continue
        if role in boundaries:
            errors.append("duplicate first/last frame boundary role")
        boundaries.add(role)
        keys, evidence = binding.get("state_keys"), binding.get("state_evidence")
        target = shot.get("continuity", {}).get("before" if role == "first_frame" else "after", {})
        if (not isinstance(keys, list) or not keys or any(not isinstance(k, str) or not k for k in keys)
                or len(set(keys)) != len(keys) or any(k not in target for k in keys)):
            errors.append("state_keys must be unique known boundary state keys")
            continue
        if not isinstance(evidence, dict) or not evidence.get("path") or not evidence.get("sha256"):
            errors.append("first/last frame binding requires state_evidence path and sha256")
            continue
        if base is None:
            continue
        problem = artifact_error(ref, base)
        if problem:
            errors.append("state reference " + problem)
            continue
        try:
            reviewed = native_evidence_document(evidence, base)
            observed = reviewed.get("observed_state")
            if (reviewed.get("approved") is not True or reviewed.get("role") != role
                    or reviewed.get("reference_sha256") != ref["sha256"]
                    or not isinstance(reviewed.get("reviewer"), str) or not reviewed["reviewer"].strip()
                    or not isinstance(observed, dict)):
                errors.append("state evidence must bind approval/reviewer/role to the exact media hash")
                continue
            for key in keys:
                if key not in observed or digest(observed[key]) != digest(target[key]):
                    errors.append("state mismatch for " + role + ": " + key)
        except (ContractError, OSError, TypeError, ValueError) as error:
            errors.append("state evidence invalid: " + str(error))
    if job.get("prompt_profile") == "lean-v1" and active - bound:
        errors.append("unbound reference in lean-v1; bind each unique active media asset")
    return errors


def render_lean_prompt(frozen):
    """Project authored cinematic fields; keep machine data in source_contract."""
    shot, job, location = frozen["shot"], frozen["job"], frozen["location"]
    fields = shot["prompt_sections"]
    actors = {actor["id"]: actor for actor in frozen["cast"]}
    bindings = "\n".join(f"{b['slot']} ({b['role']}): {b['description']}" for b in job["reference_bindings"])
    cast = "\n".join(f"{c.get('name') or c['id']}: " + "; ".join(c[k] for k in ("appearance", "wardrobe", "acting"))
                     for c in frozen["cast"])
    lines = "\n".join(f"{actors[line['speaker_id']].get('name') or line['speaker_id']}: {line['text']}"
                      for line in frozen["dialogue"])
    blocks = [("SCENE", fields["scene_context"]),
              ("OUTPUT", f"{shot['durations']['planned_s']} seconds; {frozen['aspect']}"),
              ("REFERENCE ROLES", bindings), ("CAST", cast),
              ("SPACE", "; ".join(location[k] for k in ("map", "axis", "materials", "lighting"))),
              ("FIRST FRAME", fields["first_frame"]), ("FORMAT", fields["format_mode"]),
              ("OPTICS", fields["optics"]), ("CAMERA", fields["camera"]),
              ("ACTION", fields["action_timing"]), ("PHYSICS", fields["physics"]),
              ("SOUND", fields["sound"]), ("MUSIC", fields["music_policy"]),
              ("EXACT DIALOGUE", lines or "No spoken words."),
              ("STYLE", fields["style"]), ("QUALITY", fields["quality"]),
              ("CONSTRAINTS", fields["constraints"])]
    return "\n\n".join(title + "\n" + value for title, value in blocks if value)


def validate(doc, mode="draft", base=".", current_time=None, selected=None):
    errors = []
    if not isinstance(doc, dict):
        return ["production must be an object"]
    if doc.get("schema_version") != VERSION:
        errors.append("schema_version must be 1")
    for name in ("cast", "locations", "voices", "dialogue", "shots", "jobs", "capabilities", "receipts"):
        items = doc.get(name)
        if not isinstance(items, list) or any(not isinstance(x, dict) or not isinstance(x.get("id"), str) or not x["id"] for x in items):
            errors.append(name + " must be a list of objects with nonempty string IDs")
            continue
        if len({i["id"] for i in items}) != len(items):
            errors.append(name + " has duplicate IDs")
    project = doc.get("project", {})
    if not isinstance(project, dict) or project.get("profile") not in {"microdrama", "reel"} or not project.get("id") or not project.get("aspect"):
        errors.append("project requires id, profile microdrama|reel, and aspect")
    budget = doc.get("budget")
    if not isinstance(budget, dict) or not isinstance(budget.get("limits"), dict):
        errors.append("budget.limits must be an object")
    if errors:
        return errors
    assert isinstance(budget, dict)
    for unit, amount in budget["limits"].items():
        if not unit or not number(amount) or amount < 0:
            errors.append("budget limits must be finite nonnegative amounts")
    casts, voices, locations, lines, shots, caps = [index(doc, k) for k in ("cast", "voices", "locations", "dialogue", "shots", "capabilities")]
    for actor in casts.values():
        if actor.get("voice_passport_id") and actor["voice_passport_id"] not in voices:
            errors.append(actor["id"] + ": unknown voice passport")
    for line in lines.values():
        actor = casts.get(line.get("speaker_id"))
        if not actor:
            errors.append(line["id"] + ": unknown speaker")
        elif not line.get("voice_passport_id") or line.get("voice_passport_id") != actor.get("voice_passport_id"):
            errors.append(line["id"] + ": voice identity differs from speaker passport")
        if not isinstance(line.get("text"), str) or not line["text"].strip():
            errors.append(line["id"] + ": exact dialogue text required")
    previous: dict = {}
    for shot in shots.values():
        sid = shot["id"]
        if not isinstance(shot.get("cast_ids"), list) or any(c not in casts for c in shot.get("cast_ids", [])):
            errors.append(sid + ": unknown cast IDs")
        if shot.get("location_id") not in locations:
            errors.append(sid + ": unknown location")
        if not isinstance(shot.get("dialogue_ids"), list) or any(i not in lines for i in shot.get("dialogue_ids", [])):
            errors.append(sid + ": unknown dialogue IDs")
        d = shot.get("durations", {})
        if not number(d.get("planned_s")) or d.get("planned_s", 0) <= 0:
            errors.append(sid + ": planned_s must be positive")
        for field in ("generated_s", "edit_in_s", "edit_out_s"):
            if d.get(field) is not None and (not number(d[field]) or d[field] < 0):
                errors.append(sid + ": invalid " + field)
        if number(d.get("edit_out_s")) and number(d.get("edit_in_s")) and d["edit_out_s"] <= d["edit_in_s"]:
            errors.append(sid + ": edit_out_s must exceed edit_in_s")
        if number(d.get("generated_s")) and number(d.get("edit_out_s")) and d["edit_out_s"] > d["generated_s"]:
            errors.append(sid + ": edit extends beyond generated source")
        continuity = shot.get("continuity", {})
        before, after, changes = continuity.get("before"), continuity.get("after"), continuity.get("changes")
        if not isinstance(before, dict) or not isinstance(after, dict) or not isinstance(changes, list):
            errors.append(sid + ": continuity requires before/after/changes")
            continue
        for key in before.keys() | after.keys():
            if key not in before or key not in after:
                errors.append(sid + ": continuity key must exist before and after: " + key)
                continue
            for old, new, phase in ((previous.get(key, before[key]), before[key], "between"), (before[key], after[key], "within")):
                if old != new and not any(c.get("key") == key and c.get("from") == old and c.get("to") == new and c.get("phase") == phase and c.get("reason") for c in changes if isinstance(c, dict)):
                    errors.append(sid + ": unexplained continuity change " + phase + " " + key)
        previous.update(after)
    for job in doc["jobs"]:
        jid = job["id"]
        route, estimate = job.get("route", {}), job.get("estimate", {})
        if job.get("stage") not in STAGES:
            errors.append(jid + ": invalid stage")
        if route.get("mode") not in MODES or not all(route.get(k) for k in ("capability_id", "provider", "model", "tool")):
            errors.append(jid + ": exact route required")
        if not estimate.get("unit") or not number(estimate.get("max_amount")) or estimate.get("max_amount", -1) < 0:
            errors.append(jid + ": finite max_amount and unit required")
        if type(job.get("max_attempts")) is not int or not 1 <= job["max_attempts"] <= 5:
            errors.append(jid + ": max_attempts must be 1..5")
        if job.get("stage") == "video" and job.get("shot_id") not in shots:
            errors.append(jid + ": video requires shot_id")
        if job.get("stage") == "voice":
            if not job.get("dialogue_ids") or any(i not in lines for i in job["dialogue_ids"]):
                errors.append(jid + ": voice requires dialogue_ids")
            else:
                ids = {lines[i]["voice_passport_id"] for i in job["dialogue_ids"]}
                voice = voices.get(next(iter(ids))) if len(ids) == 1 else None
                if not voice or voice.get("provider") != route.get("provider") or voice.get("model") != route.get("model"):
                    errors.append(jid + ": voice job must use one approved provider/model/passport")
        if "prompt_profile" in job or "reference_bindings" in job:
            try:
                errors.extend(jid + ": " + error for error in prompt_option_errors(freeze_inputs(doc, job)))
            except (KeyError, TypeError, ValueError):
                errors.append(jid + ": incomplete prompt profile/binding inputs")
    if errors:
        return errors
    try:
        for r in doc["receipts"]:
            job = index(doc, "jobs").get(r.get("job_id"))
            if not job or r.get("status") not in STATUSES or type(r.get("attempt")) is not int or r["attempt"] < 1:
                raise ContractError("invalid receipt structure")
            if r.get("contract_hash") != digest(freeze_inputs(doc, job)):
                errors.append(job["id"] + ": immutable generation payload changed after receipt")
            if "remote_identity_unavailable" in r or "native_tool_evidence" in r or job.get("purpose") == "voice_audition":
                native_image_identity(doc, job, r, request_payload(doc, job, r["attempt"]), base)
        ledger(doc)
    except (KeyError, TypeError, ContractError) as e:
        errors.append("invalid receipts: " + str(e))
    if mode == "draft" or errors:
        return errors
    current_time = current_time or datetime.now(timezone.utc)
    if project.get("cancelled"):
        errors.append("production is cancelled; no further request plans")
    if not doc["jobs"]:
        errors.append("ready requires at least one job")
    for job in doc["jobs"]:
        if selected and job["id"] not in selected:
            continue
        state, attempt = job_state(doc, job)
        if state == "succeeded":
            continue
        jid, route = job["id"], job["route"]
        cap = caps.get(route["capability_id"])
        if not cap:
            errors.append(jid + ": missing capability snapshot")
            continue
        if any(cap.get(k) != route[k] for k in ("provider", "model", "mode", "tool")):
            errors.append(jid + ": route differs from observed capability; no automatic substitution")
        try:
            verified, expires = timestamp(cap["verified_at"]), timestamp(cap["expires_at"])
            if not verified <= current_time < expires or (expires - verified).total_seconds() > 86400:
                errors.append(jid + ": stale capability (maximum validity 24h)")
        except (KeyError, TypeError, ValueError):
            errors.append(jid + ": invalid capability timestamps")
        proof = cap.get("proof", {})
        proof_error = artifact_error(proof.get("artifact"), base)
        if not proof.get("source") or proof_error:
            errors.append(jid + ": capability evidence missing/invalid: " + str(proof_error))
        if job["stage"] not in cap.get("stages", []) or project["aspect"] not in cap.get("aspects", []):
            errors.append(jid + ": stage/aspect unsupported by capability")
        billing = cap.get("billing", {})
        if billing.get("kind") not in {"paid", "included", "local"} or billing.get("unit") != job["estimate"]["unit"]:
            errors.append(jid + ": explicit billing kind/unit required")
        if route["mode"] == "unlimited_ui" and billing.get("kind") != "included":
            errors.append(jid + ": Unlimited UI must have observed included billing")
        if billing.get("kind") == "paid" and (not budget.get("approved") or not budget.get("approval_evidence") or job["estimate"]["max_amount"] <= 0):
            errors.append(jid + ": paid execution needs explicit budget approval and positive cost ceiling")
        if billing.get("kind") in {"included", "local"} and job["estimate"]["max_amount"] != 0:
            errors.append(jid + ": included/local route must have zero incremental estimate")
        if attempt > job["max_attempts"]:
            errors.append(jid + ": attempt limit exhausted")
        if state == "failed" and not any(a.get("attempt") == attempt and a.get("reason") and a.get("evidence") for a in job.get("retry_authorizations", [])):
            errors.append(jid + ": retry needs explicit reason and authorization evidence")
        shot = shots.get(job.get("shot_id"))
        if shot:
            fields = shot.get("prompt_sections", {})
            missing = [k for k in PROMPT_FIELDS if not isinstance(fields.get(k), str) or not fields[k].strip()]
            if missing:
                errors.append(jid + ": full cinematic sections required; missing/empty prompt_sections: " + ", ".join(missing))
            involved = [casts[c] for c in shot["cast_ids"]] + [locations[shot["location_id"]]]
            for item in involved:
                if not item.get("approved") or not item.get("references"):
                    errors.append(jid + ": unapproved/missing visual passport " + item["id"])
                for ref in item.get("references", []):
                    problem = artifact_error(ref, base)
                    if problem:
                        errors.append(jid + ": " + problem)
            loc = locations[shot["location_id"]]
            if not all(loc.get(k) for k in ("map", "axis", "lighting", "materials")):
                errors.append(jid + ": location map/axis/lighting/materials required")
            for c in shot["cast_ids"]:
                if not all(casts[c].get(k) for k in ("appearance", "wardrobe", "acting")):
                    errors.append(jid + ": visual/acting passport incomplete " + c)
        dialogue_ids = shot["dialogue_ids"] if shot else job.get("dialogue_ids", [])
        audition = job.get("purpose") == "voice_audition"
        if audition:
            duration = shot["durations"]["planned_s"] if shot else job.get("planned_duration_s")
            if job["stage"] not in {"voice", "video"} or not dialogue_ids:
                errors.append(jid + ": voice audition requires voice/video stage and explicit dialogue")
            if job["max_attempts"] != 1 or type(duration) not in (int, float) or not 0 < duration <= 15:
                errors.append(jid + ": voice audition requires one attempt and duration within (0, 15] seconds")
            if job["stage"] == "video" and (not shot or shot.get("purpose") != "voice_audition"):
                errors.append(jid + ": video audition requires a dedicated voice_audition shot")
            actor_ids = set(shot["cast_ids"] if shot else []) | {lines[line_id]["speaker_id"] for line_id in dialogue_ids}
            for actor_id in actor_ids:
                actor = casts[actor_id]
                if actor.get("identity_kind") != "fictional" or actor.get("impersonation") is not False:
                    errors.append(jid + ": audition requires explicitly fictional actors and impersonation=false")
        elif shot and shot.get("purpose") == "voice_audition":
            errors.append(jid + ": normal job cannot target an audition shot")
        for line_id in dialogue_ids:
            voice = voices[lines[line_id]["voice_passport_id"]]
            if audition:
                if (voice.get("approved") is not False or voice.get("design_only") is not True
                        or not all(isinstance(voice.get(k), str) and voice[k].strip() for k in ("provider", "model", "delivery_prompt"))
                        or not isinstance(voice.get("settings"), dict)):
                    errors.append(jid + ": audition requires complete unapproved design-only voice/settings; not observed consistency")
            elif voice.get("design_only") is True:
                errors.append(jid + ": normal job cannot use a design-only voice; observed approval required")
            elif not voice.get("approved") or not all(voice.get(k) for k in ("provider", "model", "voice_id", "delivery_prompt", "consistency_evidence")) or not isinstance(voice.get("settings"), dict):
                errors.append(jid + ": approved voice/settings/consistency evidence required")
        if job["stage"] == "image" and route["mode"] != "native_tool" and not job.get("provider_exception_reason"):
            errors.append(jid + ": native image_gen first; provider exception requires a reason")
        for ref in job.get("references", []):
            problem = artifact_error(ref, base)
            if problem:
                errors.append(jid + ": " + problem)
        if "prompt_profile" in job or "reference_bindings" in job:
            errors.extend(jid + ": " + error for error in prompt_option_errors(freeze_inputs(doc, job), base))
        try:
            request = request_payload(doc, job, attempt)
            duration = request["duration_s"]
            if duration is not None:
                allowed = cap.get("durations_s")
                if allowed and duration not in allowed:
                    errors.append(jid + ": requested duration unsupported; never silently shorten")
                elif not allowed and (not number(cap.get("min_duration_s")) or not number(cap.get("max_duration_s")) or not cap["min_duration_s"] <= duration <= cap["max_duration_s"]):
                    errors.append(jid + ": duration outside verified range")
            limit = cap.get("max_prompt_chars")
            if limit is not None and (type(limit) is not int or len(request["prompt"]) > limit):
                errors.append(jid + ": prompt exceeds capability; edit explicitly, never truncate")
            if not request["prompt"].strip():
                errors.append(jid + ": prompt is empty")
        except (KeyError, TypeError, ValueError):
            errors.append(jid + ": incomplete request inputs")
    for unit, amount in exposure(doc).items():
        if unit not in budget["limits"] or amount > budget["limits"][unit]:
            errors.append("budget exceeded or absent for " + unit + ": exposure=" + str(amount))
    return errors


def text_block(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)


def request_payload(doc, job, attempt):
    frozen = freeze_inputs(doc, job)
    option_errors = prompt_option_errors(frozen)
    if option_errors:
        raise ContractError("\n".join(option_errors))
    shot, lines = frozen["shot"], frozen["dialogue"]
    refs = copy.deepcopy(job.get("references", []))
    if shot:
        p, location = shot["prompt_sections"], frozen["location"]
        for item in frozen["cast"] + [location]:
            refs.extend({**ref, "owner_id": item["id"]} for ref in item.get("references", []))
        audio = {"ambience": p["sound"], "music_policy": p["music_policy"], "dialogue": lines,
                 "voice_passports": frozen["voices"], "rule": "Only exact quoted dialogue is spoken. Silent mouths otherwise. No added words or captions."}
        blocks = [("SCENE CONTEXT", p["scene_context"]),
                  ("OUTPUT SETTINGS", {"duration_s": shot["durations"]["planned_s"], "aspect": doc["project"]["aspect"]}),
                  ("ACTIVE REFERENCES", refs), ("LOCATION MAP", {k: location[k] for k in ("id", "map", "axis", "materials")}),
                  ("FIRST FRAME AND SPATIAL BLOCKING", {"first_frame": p["first_frame"], "continuity": shot["continuity"]}),
                  ("FORMAT MODE", p["format_mode"]), ("OPTICS", p["optics"]), ("CAMERA", p["camera"]),
                  ("ACTION TIMING", p["action_timing"]), ("PHYSICS", p["physics"]), ("LIGHTING", location["lighting"]),
                  ("AUDIO", audio), ("CHARACTER ACTING", [{k: c.get(k) for k in ("id", "appearance", "wardrobe", "acting")} for c in frozen["cast"]]),
                  ("STYLE", p["style"]), ("QUALITY", p["quality"]), ("POSITIVE CONSTRAINTS", p["constraints"])]
        prompt = "\n\n".join(title + "\n" + text_block(value) for title, value in blocks)
        if job.get("prompt_profile") == "lean-v1":
            prompt = render_lean_prompt(frozen)
        duration = shot["durations"]["planned_s"]
    else:
        prompt = job.get("prompt", "")
        duration = job.get("planned_duration_s")
        if job["stage"] == "voice":
            prompt = frozen["voices"][0]["delivery_prompt"] + "\n\n" + "\n".join(line["text"] for line in lines)
    payload = {"job_id": job["id"], "stage": job["stage"], "attempt": attempt,
               "route": copy.deepcopy(job["route"]), "duration_s": duration, "aspect": doc["project"]["aspect"],
               "prompt": prompt, "references": refs, "dialogue": lines, "voices": frozen["voices"],
               "estimate": copy.deepcopy(job["estimate"]), "contract_hash": digest(frozen)}
    if "reference_bindings" in job:
        payload["reference_bindings"] = copy.deepcopy(job["reference_bindings"])
        payload["source_contract"] = copy.deepcopy(frozen)
    if job.get("prompt_profile") == "lean-v1":
        payload["prompt_profile"] = "lean-v1"
    if job.get("purpose") == "voice_audition":
        payload["purpose"] = "voice_audition"
    payload["idempotency_key"] = digest({"project": doc["project"]["id"], "job": job["id"], "attempt": attempt, "contract": payload["contract_hash"]})
    payload["request_sha256"] = digest(payload)
    return payload


def make_plan(doc, base=".", selected=None, current_time=None):
    errors = validate(doc, "ready", base, current_time, selected)
    if errors:
        raise ContractError("\n".join(errors))
    if selected and not set(selected) <= set(index(doc, "jobs")):
        raise ContractError("Unknown selected job")
    requests, blocked = [], []
    for job in doc["jobs"]:
        if selected and job["id"] not in selected:
            continue
        state, attempt = job_state(doc, job)
        if state in {"submitted", "unknown"}:
            blocked.append({"job_id": job["id"], "action": "reconcile", "attempt": attempt})
        elif state not in {"succeeded", "cancelled"}:
            requests.append(request_payload(doc, job, attempt))
    return {"schema_version": VERSION, "project_id": doc["project"]["id"], "created_at": now_iso(),
            "execution": "NOT_EXECUTED", "requests": requests, "blocked": blocked,
            "reserved_exposure": exposure(doc), "cost_ledger": ledger(doc)}


def record_receipt(doc, plan, receipt, base="."):
    errors = validate(doc, "draft", base)
    if errors:
        raise ContractError("\n".join(errors))
    r = copy.deepcopy(receipt)
    if any(x["id"] == r.get("id") for x in doc["receipts"]):
        raise ContractError("Duplicate receipt ID; no write performed")
    if plan.get("project_id") != doc["project"]["id"]:
        raise ContractError("Plan belongs to another production")
    request = next((p for p in plan.get("requests", []) if p["job_id"] == r.get("job_id") and p["attempt"] == r.get("attempt")), None)
    if not request:
        raise ContractError("Receipt has no matching request plan")
    job = index(doc, "jobs")[r["job_id"]]
    expected = request_payload(doc, job, r["attempt"])
    if request != expected or r.get("request_sha256") != expected["request_sha256"] or r.get("idempotency_key") != expected["idempotency_key"]:
        raise ContractError("Request changed or receipt request binding is invalid")
    if not r.get("id") or r.get("status") not in STATUSES:
        raise ContractError("Receipt ID/status required")
    native_identity = native_image_identity(doc, job, r, expected, base)
    if not r.get("provider_task_id") and not r.get("provider_request_id") and not native_identity:
        if r["status"] not in {"submitted", "unknown"} or r.get("remote_identity_unknown") is not True or not r.get("submission_evidence"):
            raise ContractError("Observed remote identity required, or explicit unknown identity with submission evidence")
    attempts = latest_attempts(doc, job["id"])
    old = attempts.get(r["attempt"])
    if old and old["status"] not in {"submitted", "unknown"}:
        raise ContractError("Terminal attempt is immutable")
    if not old:
        state, next_attempt = job_state(doc, job)
        if state not in {"new", "failed"} or r["attempt"] != next_attempt:
            raise ContractError("Must reconcile existing attempt, not submit a duplicate")
        errors = validate(doc, "ready", base, selected=[job["id"]])
        if errors:
            raise ContractError("\n".join(errors))
    for prior in doc["receipts"]:
        for field in ("provider_task_id", "provider_request_id"):
            if r.get(field) and prior.get(field) == r[field] and (prior["job_id"], prior["attempt"]) != (r["job_id"], r["attempt"]):
                raise ContractError("Duplicate provider identity across attempts/jobs")
    if old and any(old.get(k) and r.get(k) != old[k] for k in ("provider_task_id", "provider_request_id")):
        raise ContractError("Cannot replace remote identity while reconciling")
    actual = r.get("actual", {})
    if any(actual.get(k) != job["route"][k] for k in ("provider", "model", "mode", "tool")):
        raise ContractError("Actual route/model must match requested route/model")
    charge = r.get("charge", {})
    if charge.get("status") not in {"confirmed", "unknown", "included"} or charge.get("unit") != job["estimate"]["unit"] or not charge.get("evidence"):
        raise ContractError("Explicit charge status/unit/evidence required for every stage")
    if charge["status"] == "unknown":
        if charge.get("amount") is not None:
            raise ContractError("Unknown charge amount must be null, not an invented zero")
    elif not number(charge.get("amount")) or charge["amount"] < 0 or (charge["status"] == "included" and charge["amount"] != 0):
        raise ContractError("Invalid charge amount")
    for prior in doc["receipts"]:
        if prior["job_id"] == r["job_id"] and prior["attempt"] == r["attempt"] and prior["charge"]["status"] == "confirmed" and charge["status"] == "confirmed" and prior["charge"]["amount"] != charge["amount"]:
            raise ContractError("Conflicting confirmed charge; reconcile accounting separately")
    if r["status"] == "succeeded":
        if not r.get("outputs"):
            raise ContractError("Success requires a real output artifact")
        for output in r["outputs"]:
            error = artifact_error(output, base)
            if error:
                raise ContractError(error)
        if job["stage"] in {"video", "voice", "music", "sfx"} and (not number(actual.get("duration_s")) or actual["duration_s"] <= 0):
            raise ContractError("Actual measured generated duration required")
        if expected["duration_s"] is not None:
            r["duration_delta_s"] = actual.get("duration_s", expected["duration_s"]) - expected["duration_s"]
        r["quality_status"] = "unreviewed_output_not_release"
        if job.get("purpose") == "voice_audition":
            r["usage_restriction"] = "voice_audition_only"
    r["contract_hash"] = expected["contract_hash"]
    r["recorded_at"] = now_iso()
    updated = copy.deepcopy(doc)
    updated["receipts"].append(r)
    if job["stage"] == "video" and r["status"] == "succeeded":
        index(updated, "shots")[job["shot_id"]]["durations"]["generated_s"] = actual["duration_s"]
    updated["cost_ledger"] = ledger(updated)
    return updated


def resume(doc):
    rows = []
    for job in doc["jobs"]:
        state, attempt = job_state(doc, job)
        action = {"submitted": "reconcile", "unknown": "reconcile", "succeeded": "keep", "cancelled": "stop", "failed": "review_retry", "new": "plan"}[state]
        if doc["project"].get("cancelled") and action in {"plan", "review_retry"}:
            action = "stop"
        rows.append({"job_id": job["id"], "state": state, "action": action, "attempt": attempt,
                     "latest_receipt": list(latest_attempts(doc, job["id"]).values())[-1] if latest_attempts(doc, job["id"]) else None})
    return {"execution": "NOT_EXECUTED", "jobs": rows, "cost_ledger": ledger(doc), "reserved_exposure": exposure(doc)}


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init"); p.add_argument("production"); p.add_argument("--profile", choices=["microdrama", "reel"], default="microdrama"); p.add_argument("--id", default="new-film")
    p = sub.add_parser("validate"); p.add_argument("production"); p.add_argument("--mode", choices=["draft", "ready"], default="draft")
    for name in ("plan", "compile"):
        p = sub.add_parser(name); p.add_argument("production"); p.add_argument("--job", action="append"); p.add_argument("--out")
    p = sub.add_parser("record"); p.add_argument("production"); p.add_argument("--plan", required=True); p.add_argument("--receipt", required=True)
    p = sub.add_parser("resume"); p.add_argument("production")
    args = parser.parse_args(argv)
    path = Path(args.production).resolve()
    try:
        if args.command == "init":
            if path.exists():
                raise ContractError("Refusing to overwrite an existing production")
            atomic_write(path, new_project(args.profile, args.id))
            result = {"created": str(path), "mode": "draft", "ready": False}
        else:
            doc = load(path)
            errors = validate(doc, "draft", path.parent)
            if errors:
                raise ContractError("\n".join(errors))
            if args.command == "validate":
                errors = validate(doc, args.mode, path.parent)
                result = {"valid": not errors, "mode": args.mode, "errors": errors}
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 1 if errors else 0
            elif args.command in {"plan", "compile"}:
                result = make_plan(doc, path.parent, args.job)
                if args.out:
                    atomic_write(args.out, result)
            elif args.command == "record":
                with writer_lock(path):
                    if load(path) != doc:
                        raise ContractError("Production changed during operation; retry under single-writer coordination")
                    new = record_receipt(doc, load(args.plan), load(args.receipt), path.parent)
                    atomic_write(path, new, overwrite=True)
                result = {"recorded": new["receipts"][-1]["id"], "cost_ledger": new["cost_ledger"]}
            else:
                result = resume(doc)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ContractError, OSError, ValueError, KeyError, TypeError) as e:
        print(json.dumps({"error": str(e), "executed": False}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
