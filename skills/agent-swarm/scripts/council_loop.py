#!/usr/bin/env python3
"""Three-provider council and the Astra loop (adapted from t3dotgg/tstack, MIT).

council     Claude Opus 5.5, GPT-6 Astra and Gemini 3.1 Pro review one brief in parallel,
            then debate the anonymized findings. Ties and lone blockers go to Liquid AI
            d1-ultra, a decision model that answers with probabilities, not prose.
astra-loop  GPT-6 Astra critiques, Claude Opus 5.5 applies the smallest fix, repeat until
            STATUS: APPROVED with zero high/medium findings or the round budget ends.

Protocol: ../references/tstack-council-and-astra-loop.md
Exit codes: 0 approved, 1 changes requested or loop did not converge, 2 usage or call
error, 3 council incomplete (a provider did not answer; no substitution).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

AGY_BRIDGE = Path(os.environ.get(
    "AGY_BRIDGE_PY", r"~/.gemini/antigravity-bridge/bin/agy-bridge.py"))
JEV_CLIENT = Path(os.environ.get("JEV_CLIENT_PY", r"~/tools\jev_client.py"))
OPUS_MODEL = "opus"
ASTRA_MODEL = "gpt-6-astra"
GEMINI_MODEL = "gemini-3.1-pro-preview"
JUDGE_ROUTE = "d1-ultra"

DELEGATES = ("opus", "astra", "gemini")
LABEL = {"opus": "Claude Opus 5.5 Ultra", "astra": "GPT-6 Astra Ultra", "gemini": "Gemini 3.1 Pro"}
SEVERITY = {"high": "high", "blocker": "high", "medium": "medium", "should": "medium",
            "low": "low", "nit": "low"}
BLOCKING = {"high", "medium"}
RANK = {"high": 0, "medium": 1, "low": 2}
GEMINI_LEVEL = {"low": "LOW", "medium": "MEDIUM", "high": "HIGH", "xhigh": "HIGH",
                "max": "HIGH", "ultra": "HIGH"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build",
             ".next", ".mypy_cache", ".pytest_cache"}
MAX_FILE_BYTES = 200_000

JUDGE_QUESTION = (
    "A code or design review council disagrees about one finding. Read the finding, the "
    "stated intent, who raised it, each reviewer's overall status and the debate votes with "
    "their evidence. Decide whether this finding must block approval.")
JUDGE_OPTIONS = {
    "real-defect": "The finding describes a real defect in the intended behaviour and the "
                   "evidence supports it; it must be fixed before approval.",
    "noise-or-nit": "The finding is wrong, refuted by the evidence, outside the stated scope, "
                    "or only a minor nit; it must not block approval.",
    "needs-human": "The evidence is insufficient, or the finding is a product or policy call "
                   "that only the owner can make.",
}

STATUS_RE = re.compile(r"^[\s>*_`#-]*(?:STATUS|VERDICT)[\s*_`]*:[\s*_`]*(APPROVED?|CHANGES)\b",
                       re.I | re.M)
SCORE_RE = re.compile(r"^[\s>*_`#-]*SCORE[\s*_`]*:[\s*_`]*(\d+(?:[.,]\d+)?)\s*/\s*10", re.I | re.M)
FINDING_RE = re.compile(
    r"^[\s>*_`-]*([FS]\d{1,3})[\s*_`]*\[\s*(high|medium|low|blocker|should|nit)\s*\]"
    r"[\s:.-]*(.+?)\s*$", re.I | re.M)
LOC_RE = re.compile(r"`?([A-Za-z0-9_.\\/-]+\.[A-Za-z0-9]{1,8}):(\d+)")
VOTE_RE = re.compile(r"^[\s>*_`-]*VOTE[\s:]+(C\d+)[\s:*_`]+(CONFIRM|REFUTE)\b[\s:.-]*(.*)$", re.I | re.M)
FIXER_RE = re.compile(r"^[\s>*_`-]*(FIXED|DISAGREE|DECLINED)[\s:*_`]+(R\d+-F\d+)\b[\s:.-]*(.*)$",
                      re.I | re.M)
RESOLVE_RE = re.compile(r"^[\s>*_`-]*(R\d+-F\d+)[\s:*_`]+(resolved|still open)\b[\s:.-]*(.*)$",
                        re.I | re.M)
MAX_SNAPSHOT_BYTES = 200_000_000


class UsageError(Exception):
    pass


@dataclass
class Finding:
    fid: str
    severity: str
    claim: str
    path: str | None
    line: int | None
    delegate: str


@dataclass
class Review:
    delegate: str
    ok: bool
    text: str = ""
    error: str = ""
    seconds: float = 0.0
    status: str | None = None
    score: float | None = None
    findings: list[Finding] = field(default_factory=list)
    votes: dict[str, tuple[str, str]] = field(default_factory=dict)


@dataclass
class Cluster:
    cid: str
    severity: str
    claim: str
    path: str | None
    line: int | None
    raisers: set[str] = field(default_factory=set)
    state: str = "open"
    votes: dict[str, tuple[str, str]] = field(default_factory=dict)
    judge: dict | None = None

    @property
    def location(self) -> str:
        if self.path and self.line:
            return f"{self.path}:{self.line}"
        return self.path or "-"

    @property
    def kept(self) -> bool:
        return self.state not in {"refuted", "judge:noise-or-nit"}

    def as_dict(self) -> dict:
        return {"id": self.cid, "severity": self.severity, "claim": self.claim,
                "location": self.location, "raised_by": sorted(self.raisers),
                "state": self.state, "kept": self.kept,
                "votes": {d: {"vote": v, "evidence": e} for d, (v, e) in self.votes.items()},
                "judge": self.judge}


# --------------------------------------------------------------------------- helpers

def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def child_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run(cmd: list[str], cwd: Path | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, timeout=timeout, env=child_env(), capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def git(args: list[str], cwd: Path) -> str:
    proc = run(["git", *args], cwd=cwd, timeout=120)
    if proc.returncode != 0:
        raise UsageError(f"git {' '.join(args)} failed in {cwd}: {proc.stderr.strip()[:300]}")
    return proc.stdout


def git_toplevel(path: Path) -> Path | None:
    proc = run(["git", "rev-parse", "--show-toplevel"], cwd=path, timeout=30)
    return Path(proc.stdout.strip()) if proc.returncode == 0 and proc.stdout.strip() else None


def read_text(path: Path) -> str | None:
    data = path.read_bytes()
    if b"\x00" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def default_out_dir(mode: str) -> Path:
    root = Path(r"~/.gemini/antigravity-bridge/state\tmp")
    base = root / "council" if root.is_dir() else Path(tempfile.gettempdir()) / "council"
    return base / f"{mode}-{time.strftime('%Y%m%d-%H%M%S')}"


# --------------------------------------------------------------------------- material

def build_material(target: Path | None, base: str, max_bytes: int) -> tuple[str, Path, str]:
    """Return (material for the brief, working dir for delegates, target kind)."""
    if target is None:
        return "", Path.cwd(), "none"
    if not target.exists():
        raise UsageError(f"--target not found: {target}")
    if target.is_file():
        text = read_text(target)
        if text is None:
            raise UsageError(f"--target is a binary file: {target}")
        material = f"### File `{target}`\n\n```\n{text}\n```\n"
        cwd, kind = git_toplevel(target.parent) or target.parent, "file"
    else:
        top = git_toplevel(target)
        if top is not None:
            material, kind = git_material(target, base), "git"
        else:
            material, kind = tree_material(target, max_bytes), "dir"
        cwd = top or target
    size = len(material.encode("utf-8"))
    if size > max_bytes:
        raise UsageError(f"material is {size} bytes, over --max-bytes {max_bytes}: "
                         "narrow --target or raise the limit")
    return material, cwd, kind


def git_material(target: Path, base: str) -> str:
    git(["rev-parse", "--verify", f"{base}^{{commit}}"], cwd=target)
    status = git(["status", "--short", "--", "."], cwd=target).rstrip()
    diff = git(["diff", base, "--", "."], cwd=target).rstrip()
    untracked = git(["ls-files", "--others", "--exclude-standard", "--", "."], cwd=target).split("\n")
    parts = [f"### Repository `{target}`, change = base `{base}` to working tree", "",
             "#### git status --short", "```", status or "(clean)", "```", "",
             f"#### git diff {base}", "```diff", diff or "(no tracked changes)", "```"]
    for rel in filter(None, untracked):
        text = read_text(target / rel)
        if text is None:
            parts.append(f"\n#### Untracked binary file `{rel}` (skipped)")
            continue
        parts += ["", f"#### Untracked file `{rel}`", "```", text.rstrip(), "```"]
    return "\n".join(parts) + "\n"


def tree_material(target: Path, max_bytes: int) -> str:
    parts, total = [f"### Directory `{target}`"], 0
    for path in sorted(target.rglob("*")):
        if any(p in SKIP_DIRS for p in path.relative_to(target).parts) or not path.is_file():
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            parts.append(f"\n#### `{path.relative_to(target)}` skipped: over {MAX_FILE_BYTES} bytes")
            continue
        text = read_text(path)
        if text is None:
            continue
        block = f"\n#### `{path.relative_to(target)}`\n```\n{text.rstrip()}\n```"
        total += len(block.encode("utf-8"))
        if total > max_bytes:
            raise UsageError(f"directory material passed --max-bytes {max_bytes} at {path}")
        parts.append(block)
    return "\n".join(parts) + "\n"


def diff_stat(target: Path, base: str) -> str:
    where = target if target.is_dir() else target.parent
    if git_toplevel(where) is None:
        return "n/a (not a git work tree)"
    args = ["diff", "--shortstat", base, "--"] + (["."] if target.is_dir() else [target.name])
    proc = run(["git", *args], cwd=where, timeout=60)
    if proc.returncode != 0:
        return f"n/a ({proc.stderr.strip()[:160]})"
    return proc.stdout.strip() or "no changes"


# --------------------------------------------------------------------------- delegates

def call_bridge(kind: str, brief: Path, out: Path, cwd: Path, effort: str, timeout: int,
                mode: str = "read-only") -> tuple[bool, str, str]:
    """Run `agy-bridge.py opus|astra`; the bridge writes the answer to `out` itself."""
    model = OPUS_MODEL if kind == "opus" else ASTRA_MODEL
    cmd = [sys.executable, str(AGY_BRIDGE), kind, "--prompt-file", str(brief), "-m", model,
           "-e", effort, "--mode", mode, "-C", str(cwd), "-o", str(out), "-t", str(timeout)]
    try:
        proc = run(cmd, timeout=timeout + 120)
    except subprocess.TimeoutExpired:
        return False, "", f"{kind}: no answer within {timeout + 120}s"
    text, err = "", ""
    try:
        res = json.loads(proc.stdout)
        text = str(res.get("response") or "").strip()
        if not res.get("ok", proc.returncode == 0):
            err = str(res.get("error") or res.get("stderr") or f"exit {proc.returncode}")[:500]
    except json.JSONDecodeError:
        err = f"bridge printed non-JSON (exit {proc.returncode}): {(proc.stdout or proc.stderr)[-400:]}"
    if not text and out.is_file():
        text = out.read_text(encoding="utf-8", errors="replace").strip()
        err = "" if text else err
    if text and not out.is_file():
        write(out, text + "\n")
    if not text and not err:
        err = f"{kind}: empty answer (exit {proc.returncode})"
    return bool(text) and not err, text, err


def gemini_generate(prompt: str, effort: str, timeout: int) -> str:
    os.environ.pop("GEMINI_API_KEY", None)
    from google import genai
    from google.genai import types

    client = genai.Client(http_options=types.HttpOptions(timeout=timeout * 1000))
    level = getattr(types.ThinkingLevel, GEMINI_LEVEL.get(effort, "HIGH"))
    resp = client.models.generate_content(
        model=GEMINI_MODEL, contents=prompt,
        config=types.GenerateContentConfig(thinking_config=types.ThinkingConfig(thinking_level=level)))
    return (resp.text or "").strip()


def call_gemini(brief: Path, out: Path, effort: str, timeout: int) -> tuple[bool, str, str]:
    if os.environ.get("GOOGLE_API_KEY"):
        try:
            text = gemini_generate(brief.read_text(encoding="utf-8"), effort, timeout)
        except Exception as exc:  # the SDK raises transport, auth and quota errors alike
            return False, "", f"gemini: {type(exc).__name__}: {str(exc)[:400]}"
        if text:
            write(out, text + "\n")
        return bool(text), text, "" if text else "gemini: empty answer"
    cmd = [sys.executable, str(AGY_BRIDGE), "exec", "--keys", "GOOGLE_API_KEY", "--pop-gemini", "--",
           sys.executable, str(Path(__file__).resolve()), "--gemini-worker", "--prompt-file",
           str(brief), "--worker-out", str(out), "--effort", effort, "--timeout", str(timeout)]
    try:
        proc = run(cmd, timeout=timeout + 120)
    except subprocess.TimeoutExpired:
        return False, "", f"gemini: no answer within {timeout + 120}s"
    if proc.returncode != 0 or not out.is_file():
        return False, "", f"gemini worker exit {proc.returncode}: {(proc.stderr or proc.stdout).strip()[-400:]}"
    text = out.read_text(encoding="utf-8", errors="replace").strip()
    return bool(text), text, "" if text else "gemini: empty answer"


def call_delegate(name: str, brief: Path, out: Path, cwd: Path, effort: str, timeout: int) -> Review:
    t0 = time.monotonic()
    if name == "gemini":
        ok, text, err = call_gemini(brief, out, effort, timeout)
    else:
        ok, text, err = call_bridge(name, brief, out, cwd, effort, timeout)
    review = Review(name, ok, text, err, round(time.monotonic() - t0, 1))
    if ok:
        parse_review(review)
    else:
        write(out.with_name(out.stem + ".error.txt"), err + "\n")
    return review


def parse_review(review: Review) -> None:
    text = review.text
    status = STATUS_RE.search(text)
    if status:
        review.status = "APPROVED" if status.group(1).upper().startswith("APPROVE") else "CHANGES"
    score = SCORE_RE.search(text)
    if score:
        review.score = float(score.group(1).replace(",", "."))
    for m in FINDING_RE.finditer(text):
        claim = m.group(3).strip().strip("*_` ")
        loc = LOC_RE.search(claim)
        review.findings.append(Finding(
            m.group(1).upper(), SEVERITY[m.group(2).lower()], claim,
            loc.group(1) if loc else None, int(loc.group(2)) if loc else None, review.delegate))
    for m in VOTE_RE.finditer(text):
        review.votes[m.group(1).upper()] = (m.group(2).upper(), m.group(3).strip())


def run_delegates(brief: Path, rnd: int, out_dir: Path, cwd: Path, effort: str,
                  timeout: int) -> dict[str, Review]:
    reviews: dict[str, Review] = {}
    with cf.ThreadPoolExecutor(max_workers=len(DELEGATES)) as pool:
        futures = {pool.submit(call_delegate, d, brief, out_dir / f"r{rnd}-{d}.md", cwd, effort,
                               timeout): d for d in DELEGATES}
        for fut in cf.as_completed(futures):
            r = fut.result()
            reviews[r.delegate] = r
            if r.ok:
                log(f"r{rnd} {r.delegate}: {r.status or 'no STATUS line'}, score {r.score}, "
                    f"{len(r.findings)} findings, {len(r.votes)} votes, {r.seconds}s")
            else:
                log(f"r{rnd} {r.delegate}: FAILED after {r.seconds}s: {r.error}")
    return reviews


# --------------------------------------------------------------------------- synthesis

def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[`*_]", "", text.lower())).strip()


def _same_path(a: str, b: str) -> bool:
    a, b = a.replace("\\", "/").lower().lstrip("./"), b.replace("\\", "/").lower().lstrip("./")
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def same_spot(f: Finding, c: Cluster) -> bool:
    if f.path and c.path and not _same_path(f.path, c.path):
        return False
    if f.path and c.path and f.line is not None and c.line is not None:
        return abs(f.line - c.line) <= 3
    return difflib.SequenceMatcher(None, _norm(f.claim), _norm(c.claim)).ratio() >= 0.6


def add_to_clusters(findings: list[Finding], clusters: list[Cluster]) -> list[Cluster]:
    """Merge findings into clusters in place; return the clusters created by this call."""
    created: list[Cluster] = []
    for f in sorted(findings, key=lambda x: RANK[x.severity]):
        hit = next((c for c in clusters if same_spot(f, c)), None)
        if hit is None:
            hit = Cluster(f"C{len(clusters) + 1}", f.severity, f.claim, f.path, f.line)
            clusters.append(hit)
            created.append(hit)
        elif RANK[f.severity] < RANK[hit.severity]:
            hit.severity = f.severity
        hit.raisers.add(f.delegate)
    return created


def classify_new(clusters: list[Cluster]) -> None:
    for c in clusters:
        if c.severity not in BLOCKING:
            c.state = "nit"
        elif len(c.raisers) >= 2:
            c.state = "consensus"
        else:
            c.state = "contested"


def apply_votes(clusters: list[Cluster], reviews: dict[str, Review]) -> None:
    for c in clusters:
        c.votes = {d: r.votes[c.cid] for d, r in reviews.items() if c.cid in r.votes}
        confirm = sum(1 for v, _ in c.votes.values() if v == "CONFIRM")
        refute = sum(1 for v, _ in c.votes.values() if v == "REFUTE")
        c.state = "confirmed" if confirm > refute else "refuted" if refute > confirm else "tie"


def judge(c: Cluster, reviews: dict[str, Review], request: str, out_dir: Path, rnd: int) -> None:
    letter = {d: chr(ord("A") + i) for i, d in enumerate(DELEGATES)}
    state = {
        "intent": request[:3000] or "(no intent given)",
        "finding": {"severity": c.severity, "location": c.location, "claim": c.claim[:1500]},
        "raised_by": sorted(letter[d] for d in c.raisers),
        "reviewers": len(DELEGATES),
        "reviewer_status": {letter[d]: (reviews[d].status or "no status") for d in reviews},
        "votes": [{"reviewer": letter[d], "vote": v, "evidence": e[:800]}
                  for d, (v, e) in sorted(c.votes.items())],
    }
    req = {"state": state, "questions": {"q": {"type": "choice", "instructions": JUDGE_QUESTION,
                                               "criteria": JUDGE_OPTIONS}}}
    req_path = out_dir / f"r{rnd}-judge-{c.cid}.request.json"
    write(req_path, json.dumps(req, ensure_ascii=False, indent=1))
    cmd = [sys.executable, str(JEV_CLIENT), "--route", JUDGE_ROUTE, "raw", str(req_path)]
    try:
        proc = run(cmd, timeout=180)
        out = json.loads(proc.stdout) if proc.returncode == 0 else None
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        proc, out = None, None
    if not out or "answers" not in out:
        detail = (proc.stderr or proc.stdout).strip()[-300:] if proc else "timeout or bad JSON"
        c.judge = {"ok": False, "error": detail}
        c.state = "judge-unavailable"
        log(f"judge {c.cid}: unavailable ({detail}); the finding stays open")
        return
    ans = out["answers"]["q"]
    c.judge = {"ok": True, "route": JUDGE_ROUTE, "model": out.get("model"),
               "choice": ans.get("choice"), "confidence": ans.get("confidence"),
               "probabilities": ans.get("probabilities"), "cost_usd": out.get("_cost_usd")}
    c.state = f"judge:{ans.get('choice')}"
    write(out_dir / f"r{rnd}-judge-{c.cid}.json", json.dumps(c.judge, ensure_ascii=False, indent=1))
    log(f"judge {c.cid}: {ans.get('choice')} (confidence {ans.get('confidence')})")


# --------------------------------------------------------------------------- briefs

FORMAT_BLOCK = """\
Reply format, one item per line, these exact prefixes:
STATUS: APPROVED or CHANGES
SCORE: <0-10>/10
F1 [high|medium|low] <file>:<line> <claim>. Fix: <suggestion>
Severity: high = the intended case is wrong. medium = a real bug callers will hit within the
intent. low = everything else (other paths, rare cases, small costs, polish).
Every high or medium finding needs evidence: file:line, a quoted line, or a failing input.
With no findings, write only the STATUS and SCORE lines."""


def council_brief(rnd: int, rounds: int, request: str, material: str, open_clusters: list[Cluster]) -> str:
    head = (f"Council review, round {rnd} of {rounds}. Review only: do not edit files, commit, "
            "push, comment on pull requests, or start subagents.\n")
    if rnd == 1:
        head += ("Work independently. Two other reviewers from other providers read the same "
                 "material in parallel; you will not see their answers this round.\n")
    else:
        head += ("Debate round. Below are the open findings of the council, anonymized. Try to "
                 "REFUTE each one against the material and the code: a false finding costs more "
                 "than a missed one, because someone will change working code for it.\n")
    body = [head, "## Request", request or "(no request text)", "", "## Material",
            material or "(no separate material: the request above is the whole input)", ""]
    if rnd > 1:
        body.append("## Open findings")
        for c in open_clusters:
            body.append(f"{c.cid} [{c.severity}] {c.location} {c.claim} "
                        f"(raised by {len(c.raisers)} of {len(DELEGATES)} reviewers)")
        body += ["", "Vote on every open finding, one line each:",
                 "VOTE C1 CONFIRM", "VOTE C2 REFUTE <evidence: file:line, quoted line, or failing input>",
                 "List only NEW findings as F-lines.", ""]
    body.append(FORMAT_BLOCK)
    return "\n".join(body) + "\n"


def astra_brief(rnd: int, rounds: int, request: str, material: str, cwd: Path, ledger: list[dict]) -> str:
    lines = [f"Astra loop, review round {rnd} of {rounds}. Review only: do not edit, commit, push, "
             "comment on pull requests, or start subagents. You are the only reviewer.",
             f"Working directory: {cwd}", "", "## Intent and scope", request or "(no intent given)",
             "", "## Material (current state)", material, "",
             "Find bugs, broken callers and mismatch with the intent. Skip style unless it hides "
             "a bug. Hold the change to the smallest scope; flag code, tests or guards the intent "
             "does not need. Other paths, rare cases, small costs and extra compatibility are low."]
    if ledger:
        lines += ["", "## Ledger from earlier rounds",
                  "Check open ids and changed code only. Mark every earlier id on its own line as",
                  "`<id> resolved` or `<id> still open: <reason>`.", ""]
        for e in ledger:
            lines.append(f"{e['id']} [{e['severity']}] {e['location']} {e['claim']} -> "
                         f"{e['outcome']}: {e['evidence'][:300]}")
        lines.append("List only NEW findings as F-lines.")
    lines += ["", FORMAT_BLOCK]
    return "\n".join(lines) + "\n"


def fixer_brief(rnd: int, request: str, target: Path, todo: list[dict]) -> str:
    lines = [f"Astra loop, fix round {rnd}. Apply the smallest fixes.",
             f"Edit only `{target}`. Do not touch other files, do not commit, push, or start subagents.",
             "", "## Intent", request or "(no intent given)", "",
             "Fix each finding with the smallest change that resolves it. Prefer deleting or "
             "narrowing code over adding locks, caches, helpers or options. If a finding is wrong "
             "or out of scope, change nothing for it and answer DISAGREE with evidence.", "",
             "## Findings"]
    lines += [f"{e['id']} [{e['severity']}] {e['location']} {e['claim']}" for e in todo]
    lines += ["", "Reply with exactly one line per finding:",
              "FIXED <id>: <what changed>", "DISAGREE <id>: <evidence: file:line, test, or output>"]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- council

def council(args, request: str, out_dir: Path) -> int:
    material, cwd, kind = build_material(args.target, args.base, args.max_bytes)
    clusters: list[Cluster] = []
    history: list[dict[str, Review]] = []
    verdict = "CHANGES"
    for rnd in range(1, args.rounds + 1):
        open_clusters = [c for c in clusters if c.severity in BLOCKING and c.kept]
        brief = out_dir / f"brief-r{rnd}.md"
        write(brief, council_brief(rnd, args.rounds, request, material, open_clusters))
        if args.dry_run:
            return dry_run_report(args, out_dir, brief, cwd, kind, material)
        log(f"round {rnd}: {len(DELEGATES)} delegates in parallel, effort {args.effort}")
        reviews = run_delegates(brief, rnd, out_dir, cwd, args.effort, args.timeout)
        history.append(reviews)
        if any(not r.ok for r in reviews.values()):
            verdict = "INCOMPLETE"
            classify_new(add_to_clusters([f for r in reviews.values() if r.ok for f in r.findings],
                                         clusters))
            break
        if rnd > 1:
            apply_votes(open_clusters, reviews)
        new = add_to_clusters([f for r in reviews.values() for f in r.findings], clusters)
        classify_new(new)
        alive = [c for c in clusters if c.severity in BLOCKING and c.kept]
        unanimous = all(r.status == "APPROVED" for r in reviews.values())
        if not alive and unanimous:
            break
        if rnd == args.rounds or not alive:
            break
    if verdict != "INCOMPLETE":
        last = history[-1]
        for c in clusters:
            if c.severity in BLOCKING and c.state in {"contested", "tie"}:
                judge(c, last, request, out_dir, len(history))
        blocking = [c for c in clusters if c.severity in BLOCKING and c.kept]
        verdict = "APPROVED" if not blocking else "CHANGES"
    return finish_council(args, out_dir, verdict, clusters, history, kind, cwd)


def finish_council(args, out_dir: Path, verdict: str, clusters: list[Cluster],
                   history: list[dict[str, Review]], kind: str, cwd: Path) -> int:
    last = history[-1] if history else {}
    unanimous = bool(last) and all(r.status == "APPROVED" for r in last.values())
    blocking = [c for c in clusters if c.severity in BLOCKING]
    md = ["# Council report", "",
          f"- Verdict: **{verdict}**" + ("" if verdict != "APPROVED" or unanimous else
                                         " (not unanimous: see dissent below)"),
          f"- Rounds run: {len(history)} of {args.rounds}; effort {args.effort}",
          f"- Material: {kind}, delegates' working dir `{cwd}`", ""]
    failed = [r for rr in history for r in rr.values() if not r.ok]
    if failed:
        md += ["## Providers that did not answer (no substitution)", ""]
        md += [f"- {LABEL[r.delegate]}: {r.error}" for r in failed] + [""]
    md += ["## Scores", "", "| Delegate | " + " | ".join(f"Round {i + 1}" for i in range(len(history))) + " |",
           "| --- |" + " --- |" * len(history)]
    for d in DELEGATES:
        md.append(f"| {LABEL[d]} | " + " | ".join(score_cell(rr.get(d), True) for rr in history) + " |")
    md += ["", "## Blocking findings that stand", ""]
    md += [cluster_line(c) for c in blocking if c.kept] or ["- none"]
    md += ["", "## Blocking findings dropped by debate or judge", ""]
    md += [cluster_line(c) for c in blocking if not c.kept] or ["- none"]
    md += ["", "## Nits (follow-ups, not blocking)", ""]
    md += [cluster_line(c) for c in clusters if c.severity not in BLOCKING] or ["- none"]
    if last and not unanimous:
        md += ["", "## Dissent", ""]
        md += [f"- {LABEL[d]}: {r.status or 'no STATUS line'}" for d, r in last.items()]
    md += ["", "## PR description snippet", "", "```markdown", "## Council review", "",
           f"Rounds: {len(history)}", "",
           "| Delegate | " + " | ".join(f"Round {i + 1}" for i in range(len(history))) + " |",
           "| --- |" + " --- |" * len(history)]
    for d in DELEGATES:
        md.append(f"| {LABEL[d]} | " + " | ".join(score_cell(rr.get(d), False) for rr in history) + " |")
    md += ["```", "", f"Files: `{out_dir}`"]
    report = {"mode": "council", "verdict": verdict, "unanimous": unanimous,
              "rounds_run": len(history), "rounds_max": args.rounds, "effort": args.effort,
              "material_kind": kind, "cwd": str(cwd),
              "delegates": [{"round": i + 1, "delegate": r.delegate, "ok": r.ok, "status": r.status,
                             "score": r.score, "findings": len(r.findings), "seconds": r.seconds,
                             "error": r.error} for i, rr in enumerate(history) for r in rr.values()],
              "clusters": [c.as_dict() for c in clusters]}
    write(out_dir / "report.md", "\n".join(md) + "\n")
    write(out_dir / "report.json", json.dumps(report, ensure_ascii=False, indent=1))
    print("\n".join(md))
    return {"APPROVED": 0, "CHANGES": 1, "INCOMPLETE": 3}[verdict]


def score_cell(r: Review | None, with_status: bool) -> str:
    if r is None or not r.ok:
        return "no answer" if with_status else "no score"
    cell = f"{r.score:g}/10" if r.score is not None else "no score"
    return f"{cell} {r.status or ''}".strip() if with_status else cell


def cluster_line(c: Cluster) -> str:
    who = ", ".join(LABEL[d] for d in sorted(c.raisers))
    extra = ""
    if c.votes:
        conf = sum(1 for v, _ in c.votes.values() if v == "CONFIRM")
        extra += f"; votes {conf} confirm / {len(c.votes) - conf} refute"
    if c.judge and c.judge.get("ok"):
        extra += f"; d1-ultra: {c.judge['choice']} ({c.judge.get('confidence')})"
    return f"- {c.cid} [{c.severity}] `{c.location}` {c.claim} (by {who}; {c.state}{extra})"


# --------------------------------------------------------------------------- astra loop

def snapshot(target: Path, out_dir: Path) -> str:
    """Copy the target aside before the first fix, so every fixer edit can be undone."""
    dest = out_dir / "snapshot-r0"
    if target.is_file():
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, dest / target.name)
        return str(dest / target.name)
    size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file()
               and not any(s in SKIP_DIRS for s in p.relative_to(target).parts))
    if size > MAX_SNAPSHOT_BYTES:
        raise UsageError(f"target is {size} bytes, too large to snapshot before fixing: "
                         "commit first and pass --base, or use --no-fix")
    shutil.copytree(target, dest / target.name, ignore=shutil.ignore_patterns(*SKIP_DIRS))
    return str(dest / target.name)


def ledger_match(f: Finding, ledger: list[dict]) -> dict | None:
    """An earlier entry the reviewer re-listed as a new F-line instead of marking it."""
    for e in ledger:
        probe = Cluster(e["id"], e["severity"], e["claim"], e.get("path"), e.get("line"))
        if e["status"] != "declined" and same_spot(f, probe):
            return e
    return None


def astra_loop(args, request: str, out_dir: Path) -> int:
    target: Path = args.target
    ledger: list[dict] = []
    attempts: dict[str, int] = {}
    stat_before = diff_stat(target, args.base) if target.exists() else "n/a"
    verdict, rounds_run, reason, rollback = "CHANGES", 0, "", ""
    for rnd in range(1, args.rounds + 1):
        material, cwd, kind = build_material(target, args.base, args.max_bytes)
        brief = out_dir / f"brief-r{rnd}.md"
        write(brief, astra_brief(rnd, args.rounds, request, material, cwd, ledger))
        if args.dry_run:
            return dry_run_report(args, out_dir, brief, cwd, kind, material)
        rounds_run = rnd
        log(f"round {rnd}: GPT-6 Astra critique, effort {args.effort}")
        review = call_delegate("astra", brief, out_dir / f"r{rnd}-astra.md", cwd, args.effort, args.timeout)
        if not review.ok:
            verdict, reason = "ERROR", f"Astra did not answer: {review.error} (not an approval)"
            break
        still_open: set[str] = set()
        for m in RESOLVE_RE.finditer(review.text):
            for e in ledger:
                if e["id"] == m.group(1).upper() and e["status"] != "declined":
                    e["status"] = "resolved" if m.group(2).lower() == "resolved" else "open"
                    if e["status"] == "open":
                        still_open.add(e["id"])
                        e["evidence"] += f" | still open (r{rnd}): {m.group(3).strip()}"
        new_blocking = 0
        for f in review.findings:
            old = ledger_match(f, ledger) if rnd > 1 else None
            if old is not None:
                old["status"] = "open"
                still_open.add(old["id"])
                continue
            entry = {"id": f"R{rnd}-{f.fid.upper()}", "round": rnd, "severity": f.severity,
                     "claim": f.claim, "path": f.path, "line": f.line,
                     "location": f"{f.path}:{f.line}" if f.path and f.line else (f.path or "-"),
                     "outcome": "open", "status": "open", "evidence": ""}
            if f.severity not in BLOCKING:
                entry.update(outcome="declined", status="declined", evidence="low severity: follow-up")
            else:
                new_blocking += 1
            ledger.append(entry)
        if review.status == "APPROVED" and not new_blocking:
            for e in ledger:
                if e["status"] == "open" and e["id"] not in still_open:
                    e["status"] = "resolved"
        write(out_dir / "ledger.json", json.dumps(ledger, ensure_ascii=False, indent=1))
        todo = [e for e in ledger if e["status"] == "open" and e["severity"] in BLOCKING]
        log(f"round {rnd}: {review.status or 'no STATUS line'}, {len(todo)} open high/medium")
        if review.status == "APPROVED" and not todo:
            verdict = "APPROVED"
            break
        if not review.status and not todo:
            verdict, reason = "CHANGES", "Astra gave no STATUS line; the round does not count as approval"
            break
        stuck = [e["id"] for e in todo if attempts.get(e["id"], 0) >= 2]
        if stuck:
            reason = f"disputed after two fix attempts: {', '.join(stuck)}; the owner decides"
            break
        if rnd == args.rounds:
            reason = "round budget spent; budget end is not approval"
            break
        if args.no_fix:
            reason = "--no-fix: fix the open findings yourself and rerun"
            break
        if not rollback:
            rollback = f"copy back {snapshot(target, out_dir)}"
        fix_cwd = target if target.is_dir() else target.parent
        fbrief = out_dir / f"fix-r{rnd}.md"
        write(fbrief, fixer_brief(rnd, request, target, todo))
        log(f"round {rnd}: Claude Opus 5.5 fixes {len(todo)} findings (workspace-write in {fix_cwd})")
        ok, text, err = call_bridge("opus", fbrief, out_dir / f"r{rnd}-opus-fix.md", fix_cwd,
                                    args.effort, args.timeout, mode="workspace-write")
        if not ok:
            verdict, reason = "ERROR", f"fixer did not answer: {err}"
            break
        for m in FIXER_RE.finditer(text):
            for e in ledger:
                if e["id"] == m.group(2).upper():
                    outcome = m.group(1).lower()
                    e["outcome"] = "fixed" if outcome == "fixed" else "disagree"
                    e["evidence"] = m.group(3).strip()
                    attempts[e["id"]] = attempts.get(e["id"], 0) + 1
        write(out_dir / "ledger.json", json.dumps(ledger, ensure_ascii=False, indent=1))
    return finish_astra(args, out_dir, verdict, reason, rounds_run, ledger, stat_before, rollback)


def finish_astra(args, out_dir: Path, verdict: str, reason: str, rounds_run: int, ledger: list[dict],
                 stat_before: str, rollback: str) -> int:
    stat_after = diff_stat(args.target, args.base)
    md = ["# Astra loop report", "", f"- Verdict: **{verdict}**" + (f" ({reason})" if reason else ""),
          f"- Rounds: {rounds_run} of {args.rounds} with {LABEL['astra']}, effort {args.effort}",
          f"- Target: `{args.target}`",
          f"- Diff vs `{args.base}` before: {stat_before}; after: {stat_after}",
          f"- Rollback: {rollback or 'nothing was edited'}", "", "## Ledger", "",
          "| id | severity | location | outcome | status | evidence |", "| --- | --- | --- | --- | --- | --- |"]
    for e in ledger:
        md.append(f"| {e['id']} | {e['severity']} | `{e['location']}` | {e['outcome']} | {e['status']} | "
                  f"{e['evidence'][:160].replace('|', '/')} |")
    if verdict == "APPROVED":
        md += ["", f"PR line: `Reviewed with astra-loop: {rounds_run} rounds with {LABEL['astra']}. "
               "Verdict: approved`"]
    md += ["", f"Files: `{out_dir}`"]
    write(out_dir / "report.md", "\n".join(md) + "\n")
    write(out_dir / "report.json", json.dumps({
        "mode": "astra-loop", "verdict": verdict, "reason": reason, "rounds_run": rounds_run,
        "rounds_max": args.rounds, "effort": args.effort, "target": str(args.target),
        "diff_before": stat_before, "diff_after": stat_after, "rollback": rollback,
        "ledger": ledger}, ensure_ascii=False, indent=1))
    print("\n".join(md))
    return 0 if verdict == "APPROVED" else 2 if verdict == "ERROR" else 1


# --------------------------------------------------------------------------- dry run, cli

def dry_run_report(args, out_dir: Path, brief: Path, cwd: Path, kind: str, material: str) -> int:
    py = Path(sys.executable).name
    lines = ["# Dry run: no model was called", "",
             f"- Mode: {args.mode}; rounds: {args.rounds}; effort: {args.effort}",
             f"- Material: {kind}, {len(material.encode('utf-8'))} bytes; delegates' working dir `{cwd}`",
             f"- Round 1 brief: `{brief}`", "", "Commands for round 1:", "```"]
    review_set = DELEGATES if args.mode == "council" else ("astra",)
    for d in review_set:
        if d == "gemini":
            via = ("in-process google.genai" if os.environ.get("GOOGLE_API_KEY") else
                   f"{py} {AGY_BRIDGE} exec --keys GOOGLE_API_KEY --pop-gemini -- {py} {Path(__file__).name} --gemini-worker ...")
            lines.append(f"gemini: {GEMINI_MODEL}, thinking {GEMINI_LEVEL.get(args.effort, 'HIGH')}, via {via}")
        else:
            model = OPUS_MODEL if d == "opus" else ASTRA_MODEL
            lines.append(f"{d}: {py} {AGY_BRIDGE} {d} --prompt-file {brief} -m {model} -e {args.effort} "
                         f"--mode read-only -C {cwd} -o {out_dir / f'r1-{d}.md'}")
    if args.mode == "council":
        lines.append(f"judge: {py} {JEV_CLIENT} --route {JUDGE_ROUTE} raw <rN-judge-Cn.request.json>")
    elif not args.no_fix:
        fix_cwd = args.target if args.target.is_dir() else args.target.parent
        lines.append(f"fixer: {py} {AGY_BRIDGE} opus --prompt-file <fix-rN.md> -m {OPUS_MODEL} "
                     f"-e {args.effort} --mode workspace-write -C {fix_cwd}")
    lines += ["```", "", "Tools present: " + ", ".join(
        f"{p.name} {'ok' if p.is_file() else 'MISSING'}" for p in (AGY_BRIDGE, JEV_CLIENT))]
    print("\n".join(lines))
    return 0


def gemini_worker(args) -> int:
    if not os.environ.get("GOOGLE_API_KEY"):
        print("gemini worker: GOOGLE_API_KEY is not in the environment", file=sys.stderr)
        return 2
    try:
        text = gemini_generate(Path(args.prompt_file).read_text(encoding="utf-8"), args.effort, args.timeout)
    except Exception as exc:  # report the SDK error to the parent instead of a traceback
        print(f"gemini worker: {type(exc).__name__}: {str(exc)[:400]}", file=sys.stderr)
        return 2
    if not text:
        print("gemini worker: empty answer", file=sys.stderr)
        return 2
    write(Path(args.worker_out), text + "\n")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="council_loop.py",
        description="Council of Claude Opus 5.5 + GPT-6 Astra + Gemini 3.1 Pro with Liquid AI "
                    "d1-ultra tie-break, or the Astra loop (Astra critiques, Opus fixes).",
        epilog="Protocol: references/tstack-council-and-astra-loop.md. "
               "Exit: 0 approved, 1 changes/not converged, 2 error, 3 council incomplete.")
    ap.add_argument("--mode", choices=("council", "astra-loop"), default="council")
    ap.add_argument("--prompt-file", help="brief: request, intent, what is out of scope (UTF-8)")
    ap.add_argument("--target", type=Path,
                    help="file, directory or git work tree to review; a git target sends `git diff --base`")
    ap.add_argument("--base", default="HEAD", help="diff base for git targets (default HEAD: uncommitted)")
    ap.add_argument("--rounds", type=int, default=None,
                    help="council: round 1 + debate rounds (default 2); astra-loop: max rounds (default 3)")
    ap.add_argument("--effort", default="max", choices=("low", "medium", "high", "xhigh", "max", "ultra"),
                    help="delegate effort (default max; Gemini maps to thinking level HIGH)")
    ap.add_argument("--timeout", type=int, default=1800, help="seconds per delegate call (default 1800)")
    ap.add_argument("--max-bytes", type=int, default=400_000, help="cap on inline material (default 400000)")
    ap.add_argument("--no-fix", action="store_true", help="astra-loop: critique once, write the ledger, stop")
    ap.add_argument("--out-dir", type=Path, help=r"default ~/.gemini/antigravity-bridge/state\tmp\council\<mode>-<time>")
    ap.add_argument("--dry-run", action="store_true", help="write briefs and print commands; call no model")
    ap.add_argument("--gemini-worker", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--worker-out", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.gemini_worker:
        if not args.prompt_file or not args.worker_out:
            ap.error("--gemini-worker needs --prompt-file and --worker-out")
        return args
    if args.rounds is None:
        args.rounds = 2 if args.mode == "council" else 3
    if not 1 <= args.rounds <= 5:
        ap.error("--rounds must be between 1 and 5 (extend past 3 only for security, auth, data loss, concurrency)")
    if args.mode == "council" and not args.prompt_file:
        ap.error("council needs --prompt-file")
    if args.mode == "astra-loop" and not args.target:
        ap.error("astra-loop needs --target")
    if args.target:
        args.target = args.target.resolve()
    return args


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if reconf:
            reconf(encoding="utf-8")
    args = parse_args(argv)
    if args.gemini_worker:
        return gemini_worker(args)
    request = Path(args.prompt_file).read_text(encoding="utf-8").strip() if args.prompt_file else ""
    out_dir = (args.out_dir or default_out_dir(args.mode)).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    for tool in (AGY_BRIDGE, JEV_CLIENT):
        if not tool.is_file() and not args.dry_run:
            print(f"missing tool: {tool}", file=sys.stderr)
            return 2
    try:
        return council(args, request, out_dir) if args.mode == "council" else astra_loop(args, request, out_dir)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
