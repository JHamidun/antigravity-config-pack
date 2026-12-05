#!/usr/bin/env python3
"""Prepare/check an explicitly observed audiovisual review bound to a final file."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from edl_render import output_allowed, probe, sha256

CHECKS = ("voice_identity", "pronunciation", "lip_sync", "continuity", "edit_pacing", "frame_artifacts", "titles_links", "audio_mix")


def covered(ranges: list, duration: float) -> bool:
    cursor = 0.0
    for start, end in sorted(ranges):
        if not 0 <= start < end <= duration + 0.05 or start > cursor + 0.05:
            return False
        cursor = max(cursor, end)
    return cursor >= duration - 0.05


def verify(final: Path, review: dict, duration: float | None = None) -> list[str]:
    failures = []
    if review.get("sha256") != sha256(final):
        failures.append("Review is not bound to the current final file")
    if duration is None:
        duration = float(probe(str(final))["format"]["duration"])
    for mode in ("watched_ranges", "listened_ranges"):
        if not covered(review.get(mode, []), duration):
            failures.append(f"Incomplete {mode}")
    if not review.get("reviewer") or not review.get("method"):
        failures.append("Reviewer/method not recorded")
    for name in CHECKS:
        check = review.get("checks", {}).get(name, {})
        if check.get("status") not in ("pass", "not_applicable") or not check.get("evidence"):
            failures.append(f"Unresolved check: {name}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("init", "check"))
    parser.add_argument("final", type=Path)
    parser.add_argument("review", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "init":
            path = output_allowed(args.review)
            if path.exists():
                raise ValueError("Review exists; choose a new version")
            data = {"schema_version": 1, "final": str(args.final.resolve()), "sha256": sha256(args.final),
                    "duration": float(probe(str(args.final))["format"]["duration"]), "reviewer": "", "method": "",
                    "watched_ranges": [], "listened_ranges": [],
                    "checks": {name: {"status": "pending", "evidence": ""} for name in CHECKS},
                    "publish_authorization": None}
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps({"review": str(path), "status": "pending"}))
            return 0
        data = json.loads(args.review.read_text(encoding="utf-8-sig"))
        failures = verify(args.final, data)
        print(json.dumps({"review_gate": "fail" if failures else "pass", "failures": failures,
                          "meaning": "Checks recorded against this file; observations are supplied by reviewer, not inferred by script.",
                          "publish_authorized": False}, ensure_ascii=False, indent=2))
        return 1 if failures else 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
