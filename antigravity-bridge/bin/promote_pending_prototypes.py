#!/usr/bin/env python3
"""promote_pending_prototypes.py - closes the Skill Router self-learning loop (config v6.6, track 2).

`post-tool-telemetry-hook.py` appends one row to `<state>/pending_prototypes.jsonl` every time the agent opened a
skill the router did not suggest. Nothing ever read that file. This promoter picks the reliable candidates and
appends them to `memory-index/learned_skill_prototypes.jsonl` (router Stage 1B ONNX boost) with
`source: "dream_promoter"`.

Pipeline (deterministic, no LLM):
  1. read pending STRICTLY read-only ("rb"); cursor + per-row statuses live in a separate state JSON;
  2. noise filter, one counter per reason: duplicate / unknown_skill / companion / oos / forwarded / short /
     conversational;
  3. embed the Stage-0 owner text ([:260]) with the router ONNX encoder (injectable `embed_fn`);
  4. per-skill complete-linkage agglomerative clustering at cos >= 0.80 (every pair inside a cluster is >= 0.80,
     no chaining); medoid = member with the highest mean cosine to the other members;
  5. promote a medoid only if (a) the cluster spans >= 2 distinct conv_id, (b) margin >= 0.05 where
     margin = own_sim (mean cosine medoid -> other members) - max cosine medoid -> nearest FOREIGN evidence
     (filtered pending rows of other skills + router index prototypes of other skills + learned prototypes of
     other skills), (e) own-catalogue affinity: the medoid's best cosine to the skill's OWN catalogue prototypes
     (router index = authored triggers / description) is >= 0.35 AND the skill ranks among the 10 nearest
     catalogue skills for the medoid text (a context-driven generic phrase such as "действуй автономно ... всё
     протестируй" opened `playwright-automation` in 3 conversations but sits at rank 253 of its catalogue -> it is
     a poison prototype, not a phrasing of the skill); no catalogue for the skill -> fail closed
     (`affinity_unavailable`). Learned prototypes are deliberately NOT own evidence here: a previously learned
     poison must not justify the next one. (c) no near-identical learned prototype of the same skill
     (cos >= 0.95) and < 25 learned, (d) the current router does not already return the skill in Tier-A for the
     medoid text (else `resolved`);
  6. at most `--limit` promotions per run, ranked by distinct conv_id, margin, cluster size.

CLI: --dry-run (default, writes NOTHING) | --apply | --status ; --json ; --pending/--state/--learned ;
     --limit 5 --min-convs 2 --cos 0.80 --margin 0.05 --min-affinity 0.35 --max-rank 10
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True  # never leave __pycache__ next to the router / in read-only trees

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

SCHEMA_VERSION = 1
PROMOTER_SOURCE = "dream_promoter"
BRIDGE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_STATE_DIR = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
MAX_PROTO_CHARS = 260
MIN_PROTO_CHARS = 12
NEAR_DUP_COS = 0.95
MAX_LEARNED_PER_SKILL = 25
# Gate (e), calibrated on the real queue (2026-11-15, 751 rows, 12 clusters with >= 2 convs): the only cluster that
# passed (a)-(d) was the poison above (own 0.219, rank 253); the closest plausible one (runbook, "обнови гермеса ...")
# had own 0.486, rank 8.
AFFINITY_MIN_COS = 0.35
AFFINITY_MAX_RANK = 10
FAST_TRACK_MIN_AFFINITY = 0.55
FAST_TRACK_MAX_RANK = 5
FAST_TRACK_MIN_MARGIN = 0.08
DEFAULT_CLUSTER_COS = 0.72
MAX_RUN_HISTORY = 100
LOCK_STALE_SEC = 900

# Skills opened because another skill's hint links to them, not because the owner asked for them. A pending row
# carries no "a script was launched" flag (and the state directory/reads.db only stores read ranges), so the list is
# applied unconditionally.
COMPANION_SKILLS = frozenset(
    {
        "de-ai-ify",
        "config-health",
        "design-taste",
        "design-guardrails",
        "content-rules",
        "design-guide",
        "brand-voice",
        "native_swarm",
        "swarm_monitor",
        "swarm_pane",
        "ru-text",
    }
)
FORWARD_KINDS = frozenset({"forwarded_topic", "forwarded_unwrapped", "forwarded_or_dump", "pasted_topic"})
ROW_REJECT_REASONS = ("unknown_skill", "companion", "oos", "forwarded", "short", "conversational")
# Cluster-level statuses that are final: such rows never become candidates again.
TERMINAL_STATUSES = frozenset({"promoted", "resolved", "rejected:near_duplicate"})
CLUSTER_VERDICTS = (
    "min_convs",
    "margin",
    "affinity",
    "affinity_unavailable",
    "near_duplicate",
    "skill_cap",
    "resolved",
    "route_unavailable",
    "limit",
    "promote",
)


class PromoterError(RuntimeError):
    """Named operational failure (router unavailable, corrupt state, lock held)."""


class Deps:
    """Everything the promoter needs from the router; tests pass deterministic fakes."""

    def __init__(
        self,
        embed: Callable[[list[str]], Any],
        stage0: Callable[[str], dict[str, Any]],
        is_conversational: Callable[[str], bool] | None = None,
        known_skills: set[str] | None = None,
        index_protos: tuple[Any, list[str]] | None = None,
        route_tier_a: Callable[[str], list[str]] | None = None,
        notes: list[str] | None = None,
    ) -> None:
        self.embed = embed
        self.stage0 = stage0
        self.is_conversational = is_conversational or (lambda _t: False)
        self.known_skills = known_skills
        self.index_protos = index_protos
        self.route_tier_a = route_tier_a
        self.notes = notes or []


# --------------------------------------------------------------------------------------------- paths / IO
def default_paths() -> dict[str, Path]:
    state_dir = Path(os.environ.get("AGY_STATE_DIR") or DEFAULT_STATE_DIR)
    return {
        "pending": state_dir / "pending_prototypes.jsonl",
        "state": Path(os.environ.get("AGY_PENDING_PROTO_STATE") or (state_dir / "pending_prototypes_state.json")),
        "learned": BRIDGE_DIR / "memory-index" / "learned_skill_prototypes.jsonl",
    }


def read_pending(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read-only parse of the pending queue. The file is opened in "rb" only: never renamed, never truncated."""
    meta: dict[str, Any] = {"exists": path.is_file(), "lines": 0, "bytes": 0, "malformed": 0}
    rows: list[dict[str, Any]] = []
    if not meta["exists"]:
        return rows, meta
    with open(path, "rb") as fh:
        data = fh.read()
    meta["bytes"] = len(data)
    for raw in data.split(b"\n"):
        if not raw.strip():
            continue
        meta["lines"] += 1
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            meta["malformed"] += 1
            continue
        if not isinstance(obj, dict):
            meta["malformed"] += 1
            continue
        rows.append(obj)
    return rows, meta


def read_learned(path: Path) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if not path.is_file():
        return out
    with open(path, "rb") as fh:
        data = fh.read()
    for raw in data.split(b"\n"):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("skill") and obj.get("query"):
            out.append(
                {
                    "skill": str(obj["skill"]).strip().lower(),
                    "query": " ".join(str(obj["query"]).split())[:MAX_PROTO_CHARS],
                    "source": str(obj.get("source", "")).strip().lower(),
                }
            )
    return out


def fresh_state() -> dict[str, Any]:
    return {"schema": SCHEMA_VERSION, "cursor": {"lines": 0, "bytes": 0}, "rows": {}, "runs": []}


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return fresh_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PromoterError(f"state_unreadable: {path}: {exc}") from exc
    if not isinstance(data, dict) or int(data.get("schema", 0)) != SCHEMA_VERSION:
        raise PromoterError(f"state_schema_mismatch: {path}: expected schema {SCHEMA_VERSION}")
    base = fresh_state()
    base.update(data)
    if not isinstance(base.get("rows"), dict) or not isinstance(base.get("runs"), list):
        raise PromoterError(f"state_malformed: {path}")
    return base


def save_state(path: Path, state: dict[str, Any]) -> None:
    """Atomic write: tmp file in the same directory + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def append_learned_line(path: Path, record: dict[str, Any]) -> None:
    """Same durability level as `learn_skill_prototype_live`: one append-mode write of one complete line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = ""
    if path.is_file() and path.stat().st_size > 0:
        with open(path, "rb") as fh:
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) != b"\n":
                prefix = "\n"  # heal a torn tail instead of gluing two JSON objects together
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(prefix + json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


class RunLock:
    """Exclusive lock file for --apply so two promoter runs cannot append the same prototype twice."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def __enter__(self) -> "RunLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in (0, 1):
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except OSError:
                    age = 0.0
                if attempt == 0 and age > LOCK_STALE_SEC:
                    try:
                        os.unlink(self.path)
                    except OSError:
                        pass
                    continue
                raise PromoterError(f"lock_held: {self.path} (age {age:.0f}s)") from None
            os.write(fd, f"{os.getpid()} {time.strftime('%Y-%m-%dT%H:%M:%S')}".encode())
            os.close(fd)
            return self
        raise PromoterError(f"lock_held: {self.path}")

    def __exit__(self, *_exc: Any) -> None:
        try:
            os.unlink(self.path)
        except OSError:
            pass


# --------------------------------------------------------------------------------------------- math
def _unit(mat: Any) -> Any:
    arr = np.asarray(mat, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    return arr / np.clip(norms, 1e-12, None)


def complete_linkage(sim: Any, threshold: float) -> list[list[int]]:
    """Agglomerative complete-linkage clustering: merge the two clusters with the highest MIN pairwise cosine while
    it is >= threshold. Deterministic: items arrive pre-sorted and `argmax` takes the first maximum (lowest pair)."""
    n = int(sim.shape[0])
    if n == 0:
        return []
    link = np.array(sim, dtype=np.float64, copy=True)
    np.fill_diagonal(link, -np.inf)
    members: dict[int, list[int]] = {i: [i] for i in range(n)}
    active = list(range(n))
    while len(active) >= 2:
        sub = link[np.ix_(active, active)]
        flat = int(np.argmax(sub))
        ai, bi = divmod(flat, len(active))
        if sub[ai, bi] < threshold:
            break
        a, b = sorted((active[ai], active[bi]))
        merged = np.minimum(link[a, :], link[b, :])
        link[a, :] = merged
        link[:, a] = merged
        link[a, a] = -np.inf
        members[a] = sorted(members[a] + members.pop(b))
        active.remove(b)
    return [members[i] for i in active]


def catalogue_affinity(mv: Any, cat_vecs: Any, cat_inv: Any, cat_names: list[str], skill: str) -> dict[str, Any]:
    """Gate (e): how close the medoid is to the skill's OWN catalogue prototypes, and where the skill ranks among all
    catalogue skills for this text. `cat_inv[k]` is the position in `cat_names` of catalogue row k."""
    if cat_vecs.shape[0] == 0 or not cat_names:
        return {"own_affinity": None, "own_rank": None, "nearest_catalogue": None}
    sims = cat_vecs @ mv
    best = np.full(len(cat_names), -np.inf)
    np.maximum.at(best, cat_inv, sims)
    top = int(np.argmax(best))
    nearest = {"skill": cat_names[top], "cos": round(float(best[top]), 4)}
    try:
        pos = cat_names.index(skill)
    except ValueError:
        return {"own_affinity": None, "own_rank": None, "nearest_catalogue": nearest}
    own = float(best[pos])
    rank = 1 + int(np.sum(best > own + 1e-9))
    return {"own_affinity": round(own, 4), "own_rank": rank, "nearest_catalogue": nearest}


def medoid_of(sim: Any, idxs: list[int]) -> tuple[int, float]:
    """Medoid = member with the highest mean cosine to the OTHER members (ties -> earliest). Singleton -> 1.0."""
    if len(idxs) == 1:
        return idxs[0], 1.0
    best_i, best_mean = idxs[0], -2.0
    for i in idxs:
        mean = float(sum(float(sim[i, j]) for j in idxs if j != i) / (len(idxs) - 1))
        if mean > best_mean + 1e-9:
            best_i, best_mean = i, mean
    return best_i, best_mean


# --------------------------------------------------------------------------------------------- filter
def row_key(conv_id: Any, step: Any, skill: str) -> str:
    return f"{conv_id}|{step}|{skill}"


def classify_row(skill: str, query: str, deps: Deps) -> tuple[str, str, str]:
    """-> (reject_reason | "", prototype_text, detail)."""
    if deps.known_skills is not None and skill not in deps.known_skills:
        return "unknown_skill", "", skill
    if skill in COMPANION_SKILLS:
        return "companion", "", skill
    st0 = deps.stage0(query) or {}
    kinds = set(st0.get("payload_kinds") or [])
    owner = st0.get("owner_positive_text")
    if owner is None:
        owner = st0.get("positive_intent_text") or ""
    text = " ".join(str(owner).split())[:MAX_PROTO_CHARS]
    oos = str(st0.get("oos_candidate") or "")
    if oos:
        return "oos", text, oos
    if "forwarded_unwrapped" in kinds:
        return "forwarded", text, "forwarded_unwrapped"  # the whole message is someone else's text
    if len(text) < MIN_PROTO_CHARS:
        fwd = sorted(kinds & FORWARD_KINDS)
        if fwd:
            return "forwarded", text, ",".join(fwd)  # the owner asked nothing: only a forward / dump
        return "short", text, f"len={len(text)}"
    if deps.is_conversational(text):
        return "conversational", text, ""
    return "", text, ""


# --------------------------------------------------------------------------------------------- analysis
def analyze(
    rows: list[dict[str, Any]],
    file_meta: dict[str, Any],
    state: dict[str, Any],
    learned: list[dict[str, str]],
    deps: Deps,
    *,
    limit: int,
    min_convs: int,
    cos: float,
    margin: float,
    min_affinity: float = AFFINITY_MIN_COS,
    max_rank: int = AFFINITY_MAX_RANK,
) -> dict[str, Any]:
    prior: dict[str, str] = state.get("rows", {})
    counters: dict[str, Any] = {
        "total_lines": file_meta.get("lines", 0),
        "malformed": file_meta.get("malformed", 0),
        "parsed_rows": len(rows),
        "new_since_cursor": max(0, int(file_meta.get("lines", 0)) - int(state.get("cursor", {}).get("lines", 0))),
        "duplicate": 0,
        "unique_rows": 0,
        "rejected": {r: 0 for r in ROW_REJECT_REASONS},
        "oos_reasons": {},
        "passed_filter": 0,
        "already_terminal": 0,
        "candidate_rows": 0,
        "skills_with_candidates": 0,
        "clusters": 0,
        "clusters_multi_row": 0,
        "clusters_multi_conv": 0,
        "verdicts": {v: 0 for v in CLUSTER_VERDICTS},
    }
    statuses: dict[str, str] = {}
    seen: set[str] = set()
    kept: list[dict[str, Any]] = []
    for r in rows:
        skill = str(r.get("opened_skill", "")).strip().lower()
        conv = str(r.get("conv_id", ""))
        step = r.get("user_step_idx", "")
        key = row_key(conv, step, skill)
        if key in seen:
            counters["duplicate"] += 1
            continue
        seen.add(key)
        reason, text, detail = classify_row(skill, str(r.get("query", "")), deps)
        if reason:
            counters["rejected"][reason] += 1
            if reason == "oos":
                counters["oos_reasons"][detail] = counters["oos_reasons"].get(detail, 0) + 1
            statuses[key] = f"rejected:{reason}"
            continue
        routed_top2 = [str(x).strip().lower() for x in (r.get("routed_top2") or []) if str(x).strip()]
        kept.append(
            {
                "key": key,
                "conv": conv,
                "step": step,
                "skill": skill,
                "ts": str(r.get("ts", "")),
                "text": text,
                "routed_top2": routed_top2,
            }
        )
    counters["unique_rows"] = len(seen)
    counters["passed_filter"] = len(kept)

    texts = sorted({k["text"] for k in kept})
    tvec: dict[str, Any] = {}
    if texts:
        mat = _unit(deps.embed(texts))
        if mat.shape[0] != len(texts):
            raise PromoterError(f"embed_shape_mismatch: got {mat.shape[0]} vectors for {len(texts)} texts")
        tvec = {t: mat[i] for i, t in enumerate(texts)}
    dim = int(next(iter(tvec.values())).shape[0]) if tvec else 0

    # Foreign evidence pools (rows of terminal clusters stay evidence: "this phrasing also opened skill Y").
    pend_vecs = np.array([tvec[k["text"]] for k in kept], dtype=np.float64) if kept else np.zeros((0, dim))
    pend_skills = np.array([k["skill"] for k in kept], dtype=object)
    idx_vecs, idx_skills = np.zeros((0, dim)), np.array([], dtype=object)
    if deps.index_protos is not None and dim:
        iv = _unit(deps.index_protos[0]) if len(deps.index_protos[1]) else np.zeros((0, dim))
        if iv.shape[0] and iv.shape[1] == dim:
            idx_vecs, idx_skills = iv, np.array([str(s).lower() for s in deps.index_protos[1]], dtype=object)
    # Gate (e) catalogue = router index prototypes only (authored triggers / description), grouped per skill.
    cat_names: list[str] = sorted({str(s) for s in idx_skills.tolist()})
    cat_pos = {nm: p for p, nm in enumerate(cat_names)}
    cat_inv = np.array([cat_pos[str(s)] for s in idx_skills.tolist()], dtype=np.int64)
    lrn_vecs, lrn_skills = np.zeros((0, dim)), np.array([], dtype=object)
    if learned and dim:
        lrn_vecs = _unit(deps.embed([l["query"] for l in learned]))
        lrn_skills = np.array([l["skill"] for l in learned], dtype=object)
    learned_count: dict[str, int] = {}
    for l in learned:
        learned_count[l["skill"]] = learned_count.get(l["skill"], 0) + 1

    cand_rows: list[dict[str, Any]] = []
    for k in kept:
        if prior.get(k["key"]) in TERMINAL_STATUSES:
            counters["already_terminal"] += 1
            statuses[k["key"]] = prior[k["key"]]
        else:
            cand_rows.append(k)
    counters["candidate_rows"] = len(cand_rows)

    by_skill: dict[str, list[dict[str, Any]]] = {}
    for k in cand_rows:
        by_skill.setdefault(k["skill"], []).append(k)
    counters["skills_with_candidates"] = len(by_skill)

    clusters: list[dict[str, Any]] = []
    for skill in sorted(by_skill):
        grp = sorted(by_skill[skill], key=lambda x: (x["ts"], x["key"]))
        vecs = np.array([tvec[g["text"]] for g in grp], dtype=np.float64)
        sim = np.round(vecs @ vecs.T, 6)
        for idxs in complete_linkage(sim, cos):
            m_i, own = medoid_of(sim, idxs)
            mv = vecs[m_i]
            med = grp[m_i]
            nearest = {"kind": "", "skill": "", "cos": -1.0, "same_turn": False}
            mask = pend_skills != skill
            if mask.any():
                sims_p = pend_vecs[mask] @ mv
                j = int(np.argmax(sims_p))
                other = [k for k, keep in zip(kept, mask.tolist()) if keep][j]
                nearest = {
                    "kind": "pending",
                    "skill": other["skill"],
                    "cos": float(sims_p[j]),
                    "same_turn": any(other["conv"] == grp[i]["conv"] and other["step"] == grp[i]["step"] for i in idxs),
                }
            for kind, pool_v, pool_s in (("index", idx_vecs, idx_skills), ("learned", lrn_vecs, lrn_skills)):
                if pool_v.shape[0]:
                    fmask = pool_s != skill
                    if fmask.any():
                        sims_f = pool_v[fmask] @ mv
                        j = int(np.argmax(sims_f))
                        if float(sims_f[j]) > nearest["cos"]:
                            nearest = {"kind": kind, "skill": str(pool_s[fmask][j]), "cos": float(sims_f[j]), "same_turn": False}
            foreign_max = max(0.0, float(nearest["cos"])) if nearest["kind"] else 0.0
            support = len({grp[i]["conv"] for i in idxs})
            aff = catalogue_affinity(mv, idx_vecs, cat_inv, cat_names, skill)
            own_aff = aff.get("own_affinity")
            own_rk = aff.get("own_rank")
            ft_margin = round(float(own_aff) - foreign_max, 4) if own_aff is not None else -1.0
            missed_by_router = skill not in (med.get("routed_top2") or [])
            fast_track_ok = bool(
                support < min_convs
                and support >= 1
                and missed_by_router
                and own_aff is not None
                and own_aff >= FAST_TRACK_MIN_AFFINITY - 1e-9
                and own_rk is not None
                and own_rk <= FAST_TRACK_MAX_RANK
                and ft_margin >= FAST_TRACK_MIN_MARGIN - 1e-9
            )
            clusters.append(
                {
                    "skill": skill,
                    "cluster_size": len(idxs),
                    "support_convs": support,
                    "medoid_key": med["key"],
                    "medoid_text": med["text"],
                    "medoid": med["text"][:100],
                    "own_sim": round(own, 4),
                    "foreign_max": round(foreign_max, 4),
                    "margin": ft_margin if fast_track_ok else round(own - foreign_max, 4),
                    "fast_track": fast_track_ok,
                    "nearest_foreign": {**nearest, "cos": round(float(nearest["cos"]), 4)},
                    **aff,
                    "keys": [grp[i]["key"] for i in idxs],
                    "_vec": mv,
                    "verdict": "",
                }
            )
    counters["clusters"] = len(clusters)
    counters["clusters_multi_row"] = sum(1 for c in clusters if c["cluster_size"] >= 2)
    counters["clusters_multi_conv"] = sum(1 for c in clusters if c["support_convs"] >= 2)

    # Gates (a) support (or v7.6 high-affinity 1-conv fast track), (b) margin and (e) own-catalogue affinity, then rank;
    # (c) near-duplicate / cap and (d) re-route run in rank order.
    survivors: list[dict[str, Any]] = []
    for c in clusters:
        if c["support_convs"] < min_convs and not c.get("fast_track"):
            c["verdict"] = "min_convs"
        elif c.get("fast_track"):
            survivors.append(c)
        elif c["margin"] < margin - 1e-9:
            c["verdict"] = "margin"
        elif c["own_affinity"] is None:
            c["verdict"] = "affinity_unavailable"  # fail closed: no catalogue prototype of the skill to compare with
        elif c["own_affinity"] < min_affinity - 1e-9 or c["own_rank"] > max_rank:
            c["verdict"] = "affinity"
        else:
            survivors.append(c)
    survivors.sort(key=lambda c: (-c["support_convs"], -c["margin"], -c["cluster_size"], c["skill"], c["medoid_key"]))

    picked: list[dict[str, Any]] = []
    run_vecs: dict[str, list[Any]] = {}
    for c in survivors:
        skill = c["skill"]
        same_learned = [lrn_vecs[i] for i in range(lrn_vecs.shape[0]) if lrn_skills[i] == skill] + run_vecs.get(skill, [])
        near = max((float(v @ c["_vec"]) for v in same_learned), default=-1.0)
        c["near_learned_cos"] = round(near, 4) if same_learned else None
        if near >= NEAR_DUP_COS - 1e-9:
            c["verdict"] = "near_duplicate"
            continue
        if learned_count.get(skill, 0) + len(run_vecs.get(skill, [])) >= MAX_LEARNED_PER_SKILL:
            c["verdict"] = "skill_cap"
            continue
        if deps.route_tier_a is None:
            c["verdict"] = "route_unavailable"  # fail closed: gate (d) cannot be proven
            continue
        tier_a = [str(x).lower() for x in (deps.route_tier_a(c["medoid_text"]) or [])]
        c["router_tier_a"] = tier_a
        if skill in tier_a:
            c["verdict"] = "resolved"
            continue
        if len(picked) >= limit:
            c["verdict"] = "limit"
            continue
        c["verdict"] = "promote"
        picked.append(c)
        run_vecs.setdefault(skill, []).append(c["_vec"])

    final_status = {"resolved": "resolved", "near_duplicate": "rejected:near_duplicate", "promote": "promoted"}
    for c in clusters:
        counters["verdicts"][c["verdict"]] += 1
        st = final_status.get(c["verdict"], f"pending:{c['verdict']}")
        for key in c["keys"]:
            statuses[key] = st
        c.pop("_vec", None)

    public = [{k: v for k, v in c.items() if k != "keys"} for c in clusters]
    candidates = sorted(
        (c for c in public if c["support_convs"] >= min_convs or c.get("fast_track")),
        key=lambda c: (-c["support_convs"], -c["margin"], -c["cluster_size"], c["skill"], c["medoid_key"]),
    )
    return {
        "counters": counters,
        "statuses": statuses,
        "clusters": clusters,
        "clusters_multi_row": [c for c in public if c["cluster_size"] >= 2],
        "candidates": candidates,
        "to_promote": picked,  # rank order: distinct convs, margin, cluster size
    }


# --------------------------------------------------------------------------------------------- run
def run(
    pending_path: Path,
    state_path: Path,
    learned_path: Path,
    *,
    apply: bool = False,
    deps: Deps | None = None,
    embed_fn: Callable[[list[str]], Any] | None = None,
    limit: int = 5,
    min_convs: int = 2,
    cos: float = DEFAULT_CLUSTER_COS,
    margin: float = 0.05,
    min_affinity: float = AFFINITY_MIN_COS,
    max_rank: int = AFFINITY_MAX_RANK,
) -> dict[str, Any]:
    """Analyze the pending queue; with apply=True append promotions + persist state. Dry-run writes nothing."""
    if deps is None:
        deps = build_router_deps()
    if embed_fn is not None:
        deps.embed = embed_fn

    def _once() -> dict[str, Any]:
        rows, meta = read_pending(pending_path)
        state = load_state(state_path)
        learned = read_learned(learned_path)
        rep = analyze(
            rows, meta, state, learned, deps,
            limit=limit, min_convs=min_convs, cos=cos, margin=margin, min_affinity=min_affinity, max_rank=max_rank,
        )
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        written: list[dict[str, Any]] = []
        if apply:
            for c in rep["to_promote"]:
                record = {
                    "ts": now,
                    "skill": c["skill"],
                    "query": c["medoid_text"][:MAX_PROTO_CHARS],
                    "source": PROMOTER_SOURCE,
                    "support_convs": c["support_convs"],
                    "cluster_size": c["cluster_size"],
                    "margin": c["margin"],
                }
                append_learned_line(learned_path, record)
                written.append(record)
            state["rows"].update(rep["statuses"])
            state["cursor"] = {"lines": meta["lines"], "bytes": meta["bytes"]}
            state["pending_path"] = str(pending_path)
            state["runs"] = (state["runs"] + [{"ts": now, "mode": "apply", "promoted": len(written), "counters": rep["counters"]}])[-MAX_RUN_HISTORY:]
            save_state(state_path, state)
        strip = ("keys", "medoid_text")
        return {
            "ok": True,
            "mode": "apply" if apply else "dry-run",
            "ts": now,
            "paths": {"pending": str(pending_path), "state": str(state_path), "learned": str(learned_path)},
            "thresholds": {
                "limit": limit,
                "min_convs": min_convs,
                "cos": cos,
                "margin": margin,
                "min_affinity": min_affinity,
                "max_rank": max_rank,
                "near_dup_cos": NEAR_DUP_COS,
                "max_learned_per_skill": MAX_LEARNED_PER_SKILL,
            },
            "pending_file": meta,
            "learned_rows_before": len(learned),
            "counters": rep["counters"],
            "clusters_multi_row": rep["clusters_multi_row"],
            "candidates": [{k: v for k, v in c.items() if k not in strip} for c in rep["candidates"]],
            "to_promote": [{k: v for k, v in c.items() if k not in strip} | {"query": c["medoid_text"][:MAX_PROTO_CHARS]} for c in rep["to_promote"]],
            "written": {"learned_lines": len(written), "state": bool(apply)},
            "notes": list(deps.notes),
        }

    if not apply:
        return _once()
    with RunLock(state_path.with_name(state_path.name + ".lock")):
        return _once()


def status(pending_path: Path, state_path: Path, learned_path: Path) -> dict[str, Any]:
    """Read-only snapshot of the queue / state / learned file. Never imports the router."""
    _rows, meta = read_pending(pending_path)
    state = load_state(state_path)
    by_status: dict[str, int] = {}
    for st in state["rows"].values():
        by_status[st] = by_status.get(st, 0) + 1
    by_source: dict[str, int] = {}
    for l in read_learned(learned_path):
        by_source[l["source"] or "?"] = by_source.get(l["source"] or "?", 0) + 1
    return {
        "ok": True,
        "mode": "status",
        "paths": {"pending": str(pending_path), "state": str(state_path), "learned": str(learned_path)},
        "pending_file": meta,
        "state_exists": state_path.is_file(),
        "schema": state.get("schema"),
        "cursor": state.get("cursor"),
        "backlog_lines": max(0, int(meta["lines"]) - int(state.get("cursor", {}).get("lines", 0))),
        "rows_by_status": dict(sorted(by_status.items())),
        "learned_by_source": dict(sorted(by_source.items())),
        "runs": len(state["runs"]),
        "last_run": (state["runs"][-1] if state["runs"] else None),
    }


# --------------------------------------------------------------------------------------------- router adapter
def load_router() -> Any:
    """Import the router with replays silenced: no decisions log, no FRIDA autostart, no cloud Stage 3."""
    os.environ["AGY_DECISIONS_LOG"] = "0"
    os.environ["AGY_FRIDA_AUTOSTART"] = "0"
    os.environ["AGY_STAGE3_CLOUD"] = "0"
    bin_dir = str(Path(__file__).resolve().parent)
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    last: Exception | None = None
    for attempt in range(3):
        try:
            import skill_router_head  # noqa: PLC0415

            return skill_router_head
        except SyntaxError as exc:  # the router file is being edited right now: wait and retry
            last = exc
            sys.modules.pop("skill_router_head", None)
            if attempt < 2:
                time.sleep(30)
    raise PromoterError(f"router_import_failed: {last}")


def build_router_deps(srh: Any | None = None) -> Deps:
    srh = srh or load_router()
    notes: list[str] = []
    if not srh.ROUTER_INDEX_JSON.is_file():
        raise PromoterError(f"router_index_missing: {srh.ROUTER_INDEX_JSON}")
    # Read the cached index directly: build_or_load_index() may REBUILD tmp/ artifacts, a promoter must not.
    index = json.loads(srh.ROUTER_INDEX_JSON.read_text(encoding="utf-8"))
    skills = index.get("skills") or []
    if not skills:
        raise PromoterError("router_index_empty")
    names = [str(s["name"]) for s in skills]
    onnx = srh._ONNX
    if not onnx.ensure_loaded():
        raise PromoterError(f"onnx_encoder_unavailable: {getattr(onnx, 'last_error', '')}")
    file_tok_re = getattr(srh, "_S0_FILE_TOKEN_RE", None)
    ws = getattr(srh, "_ws", lambda s: " ".join(s.split()))

    def embed(texts: list[str]) -> Any:
        # Query-side embedding exactly as Stage 1B does it: no prefix, file tokens removed.
        return onnx.encode([ws(file_tok_re.sub(" ", t)) if file_tok_re is not None else t for t in texts])

    index_protos = None
    try:
        z = np.load(srh.ROUTER_VECS_NPZ, allow_pickle=False)
        pidx = [int(x) for x in z["proto_skill_idx"].tolist()]
        sig = str(z["sig"]) if "sig" in z.files else ""
        if z["proto_vecs"].shape[0] != len(pidx) or (pidx and max(pidx) >= len(names)) or (sig and index.get("sig") and sig != index.get("sig")):
            notes.append("index_prototypes_skipped: vectors misaligned with the skill index")
        else:
            index_protos = (z["proto_vecs"], [names[i] for i in pidx])
    except Exception as exc:  # missing / unreadable npz -> margin uses pending + learned evidence only
        notes.append(f"index_prototypes_unavailable: {type(exc).__name__}: {exc}")

    def route_tier_a(text: str) -> list[str]:
        out = srh.decide_skills(text, top_k=2, use_onnx=True, use_jev=False, index_data=index, conv_id="__promoter__")
        return [str(c.get("name", "")) for c in out.get("choices", []) if c.get("routing_tier") == "A"]

    return Deps(
        embed=embed,
        stage0=srh.extract_stage0_intent,
        is_conversational=srh.is_conversational_only,
        known_skills={n.lower() for n in names},
        index_protos=index_protos,
        route_tier_a=route_tier_a,
        notes=notes,
    )


# --------------------------------------------------------------------------------------------- CLI
def render_text(rep: dict[str, Any]) -> str:
    if rep.get("mode") == "status":
        lines = [
            "promote_pending_prototypes: status",
            f"  pending : {rep['paths']['pending']} ({rep['pending_file']['lines']} lines, {rep['pending_file']['bytes']} bytes)",
            f"  state   : {rep['paths']['state']} (exists={rep['state_exists']}, cursor={rep['cursor']}, backlog={rep['backlog_lines']})",
            f"  rows by status   : {rep['rows_by_status'] or '-'}",
            f"  learned by source: {rep['learned_by_source'] or '-'}",
            f"  runs: {rep['runs']}; last: {(rep['last_run'] or {}).get('ts', '-')}",
        ]
        return "\n".join(lines)
    c = rep["counters"]
    rej = c["rejected"]
    lines = [
        f"promote_pending_prototypes: {rep['mode']}",
        f"  pending : {rep['paths']['pending']}",
        f"  rows    : {c['total_lines']} lines ({c['malformed']} malformed, {c['new_since_cursor']} new since cursor)"
        f" -> {c['unique_rows']} unique ({c['duplicate']} duplicates)",
        "  rejected: " + ", ".join(f"{k}={rej[k]}" for k in ROW_REJECT_REASONS),
        f"  passed  : {c['passed_filter']} rows ({c['already_terminal']} already terminal) -> {c['candidate_rows']} candidate rows"
        f" in {c['skills_with_candidates']} skills",
        f"  clusters: {c['clusters']} ({c['clusters_multi_row']} multi-row, {c['clusters_multi_conv']} with >= {rep['thresholds']['min_convs']} convs)",
        "  verdicts: " + ", ".join(f"{k}={v}" for k, v in c["verdicts"].items() if v),
        "  candidates (support >= min-convs):",
    ]
    for cd in rep["candidates"]:
        nf = cd["nearest_foreign"]
        nc = cd.get("nearest_catalogue") or {}
        lines.append(
            f"    [{cd['verdict']}] {cd['skill']} convs={cd['support_convs']} size={cd['cluster_size']} own={cd['own_sim']}"
            f" foreign={cd['foreign_max']} ({nf['kind']}:{nf['skill']}{' same-turn' if nf['same_turn'] else ''}) margin={cd['margin']}"
            f" affinity={cd.get('own_affinity')} rank={cd.get('own_rank')} (catalogue top: {nc.get('skill', '-')} {nc.get('cos', '-')})"
            f" | {cd['medoid']}"
        )
    if not rep["candidates"]:
        lines.append("    (none)")
    verb = "PROMOTED" if rep["mode"] == "apply" else "would promote"
    lines.append(f"  {verb}: {len(rep['to_promote'])} (limit {rep['thresholds']['limit']})")
    for cd in rep["to_promote"]:
        lines.append(f"    + {cd['skill']} convs={cd['support_convs']} margin={cd['margin']} | {cd['medoid']}")
    lines.append(f"  written : learned_lines={rep['written']['learned_lines']} state={rep['written']['state']}")
    for n in rep.get("notes") or []:
        lines.append(f"  note    : {n}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    dp = default_paths()
    ap = argparse.ArgumentParser(description="Promote reliable pending skill prototypes into the router's learned set.")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="analyze only, write nothing (default)")
    mode.add_argument("--apply", action="store_true", help="append promotions to learned + persist state")
    mode.add_argument("--status", action="store_true", help="show queue / state / learned counters (no router import)")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--pending", type=Path, default=dp["pending"])
    ap.add_argument("--state", type=Path, default=dp["state"])
    ap.add_argument("--learned", type=Path, default=dp["learned"])
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--min-convs", type=int, default=2)
    ap.add_argument("--cos", type=float, default=DEFAULT_CLUSTER_COS)
    ap.add_argument("--margin", type=float, default=0.05)
    ap.add_argument("--min-affinity", type=float, default=AFFINITY_MIN_COS, help="gate (e): medoid -> own catalogue cosine")
    ap.add_argument("--max-rank", type=int, default=AFFINITY_MAX_RANK, help="gate (e): own skill rank among catalogue skills")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        if args.status:
            rep = status(args.pending, args.state, args.learned)
        else:
            rep = run(
                args.pending,
                args.state,
                args.learned,
                apply=bool(args.apply),
                limit=max(0, args.limit),
                min_convs=max(1, args.min_convs),
                cos=args.cos,
                margin=args.margin,
                min_affinity=args.min_affinity,
                max_rank=max(1, args.max_rank),
            )
    except PromoterError as exc:
        err = {"ok": False, "error": str(exc)}
        print(json.dumps(err, ensure_ascii=False) if args.json else f"promote_pending_prototypes: ERROR {exc}", file=sys.stderr if not args.json else sys.stdout)
        return 2
    print(json.dumps(rep, ensure_ascii=False, indent=1) if args.json else render_text(rep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
