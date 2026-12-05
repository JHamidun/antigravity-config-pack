"""Combine private local rules and NVIDIA evidence; never auto-approve a skill."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

HERE = Path(__file__).resolve().parent
# Claude port: the personal line is the canonical scanner shared with leak-scan, not a copy.
PERSONAL_SCANNER = Path.home() / ".claude" / "skills" / "leak-scan" / "scripts" / "skill_injection_scan.py"
DEFAULT_NVIDIA = Path(r"~\.codex\tools\skillspector\Scripts\python.exe")
# Importing skillspector.cli alone took 2-4 minutes on this machine; 180 s lost whole reports.
DEFAULT_NVIDIA_TIMEOUT = 900
PERSONAL_TIMEOUT = 180
# Reports and scanner state must never land in active skill/plugin roots.
PROTECTED_ROOTS = tuple(Path.home() / part for part in (
    ".claude/skills", ".claude/plugins", ".claude/agents", ".claude/commands",
    ".codex/skills", ".agents"))
MAX_FILES = 4000
MAX_BYTES = 40 * 1024 * 1024


def preflight(target):
    target = target.absolute()
    for path in [target, *target.parents]:
        if path.is_symlink() or path.is_junction():
            raise ValueError("Filesystem links are not accepted")
    target = target.resolve(strict=True)
    if not (target.is_file() or target.is_dir()):
        raise ValueError("Target must be a regular local file or directory")
    count = total = 0
    paths = [target] if target.is_file() else target.rglob("*")
    for path in paths:
        if path.is_symlink() or path.is_junction():
            raise ValueError("Target contains a filesystem link; scan stopped before reading it")
        if path.is_file():
            details = path.stat()
            if details.st_nlink > 1:
                raise ValueError("Target contains a hard-linked file")
            count += 1
            total += details.st_size
            if count > MAX_FILES or total > MAX_BYTES or details.st_size > 2 * 1024 * 1024:
                raise ValueError("Target exceeds bounded local audit limits")
    return target


def child_environment(state):
    # Copy only non-secret runtime variables, not the agent's credential environment.
    allowed = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "PATH")
    result = {key: os.environ[key] for key in allowed if key in os.environ}
    result.update({"HOME": str(state), "USERPROFILE": str(state), "TEMP": str(state),
                   "TMP": str(state), "XDG_CACHE_HOME": str(state),
                   "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8",
                   "LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false",
                   "AWS_EC2_METADATA_DISABLED": "true", "SKILLSPECTOR_OSV_TIMEOUT": "1"})
    return result


def run_json(command, state, timeout=PERSONAL_TIMEOUT):
    try:
        result = subprocess.run(command, cwd=state, env=child_environment(state),
                                stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        # One slow line must not discard the other line's evidence or the report itself.
        return {"status": "incomplete", "reason": "timeout"}
    if len(result.stdout) > 4 * 1024 * 1024 or len(result.stderr) > 1024 * 1024:
        raise ValueError("Scanner output exceeded report limits")
    try:
        data = json.loads(result.stdout)
    except (ValueError, TypeError):
        return {"status": "incomplete", "exit_code": result.returncode,
                "reason": "Scanner did not return a JSON report; raw diagnostics withheld"}
    if not isinstance(data, dict):
        return {"status": "incomplete", "reason": "Unexpected report schema"}
    return {"exit_code": result.returncode, "data": data}


def summarize_personal(result):
    if "data" not in result:
        return result
    data = result["data"]
    findings = [{"rule": f.get("rule_id"), "severity": f.get("severity"),
                 "file": f.get("path"), "line": f.get("line")}
                for f in data.get("findings", [])]
    incomplete = (result["exit_code"] not in (0, 1) or data.get("files_scanned", 0) == 0
                  or data.get("files_skipped", 0) > 0 or bool(data.get("vendor_dirs_skipped"))
                  or any(f["rule"] in ("fs.symlink", "fs.binary_artifact") for f in findings))
    return {"status": "incomplete" if incomplete else "completed",
            "exit_code": result["exit_code"], "files_scanned": data.get("files_scanned", 0),
            "files_skipped": data.get("files_skipped", 0), "findings": findings}


def summarize_nvidia(result):
    if "data" not in result:
        return result
    data = result["data"]
    if not (isinstance(data.get("issues"), list)
            and isinstance(data.get("analysis_completeness"), dict)
            and isinstance(data.get("risk_assessment"), dict)):
        return {"status": "incomplete", "reason": "Unexpected report schema; scan one skill at a time"}
    findings = [{"rule": f.get("id"), "severity": f.get("severity"),
                 "file": f.get("location", {}).get("file"),
                 "line": f.get("location", {}).get("start_line")}
                for f in data["issues"]]
    coverage = data["analysis_completeness"]
    safe_coverage = {key: coverage.get(key) for key in (
        "is_complete", "coverage_percent", "fully_inspected_files",
        "partially_inspected_files", "entirely_uninspected_files")}
    safe_coverage["limitations_count"] = len(coverage.get("limitations", []))
    safe_coverage["analyzer_statuses"] = [{"analyzer_id": a.get("analyzer_id"),
        "status": a.get("status"), "reason_code": a.get("reason_code")}
        for a in coverage.get("analyzer_statuses", [])]
    complete = (result["exit_code"] in (0, 1) and data.get("execution_successful") is True
                and coverage.get("is_complete") is True)
    return {"status": "completed" if complete else "incomplete",
            "exit_code": result["exit_code"], "risk_score": data["risk_assessment"].get("score"),
            "severity": data["risk_assessment"].get("severity"), "analysis_completeness": safe_coverage,
            "llm_used": False, "network_enabled": False, "findings": findings}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--nvidia-python", type=Path, default=DEFAULT_NVIDIA)
    parser.add_argument("--nvidia-timeout", type=int, default=DEFAULT_NVIDIA_TIMEOUT,
                        help="seconds before the NVIDIA line is reported incomplete (default: %(default)s)")
    args = parser.parse_args(argv)
    if args.nvidia_timeout <= 0:
        raise ValueError("--nvidia-timeout must be a positive number of seconds")
    target = preflight(args.target)
    output = args.output.absolute()
    if output.is_dir():
        raise ValueError("--output is a report file path (e.g. <dir>/report.json), not a directory")
    if output.resolve().is_relative_to(target if target.is_dir() else target.parent):
        raise ValueError("Report must be outside the scanned target directory")
    if any(output.resolve().is_relative_to(root.resolve()) for root in PROTECTED_ROOTS):
        raise ValueError("Report must not be written into an active skill/plugin root; use the session scratchpad")
    output.parent.mkdir(parents=True, exist_ok=True)
    state = output.parent / (".audit-state-" + uuid.uuid4().hex)
    state.mkdir()
    personal = summarize_personal(run_json(
        [sys.executable, "-I", "-B", str(PERSONAL_SCANNER), str(target), "--json", "--include-vendor"], state))
    if args.nvidia_python.is_file():
        nvidia = summarize_nvidia(run_json(
            [str(args.nvidia_python), "-I", "-B", str(HERE / "nvidia_static.py"), "scan", str(target),
             "--no-llm", "--format", "json", "--fail-on-incomplete", "--fail-on-findings"], state,
            timeout=args.nvidia_timeout))
    else:
        nvidia = {"status": "unavailable", "reason": "SkillSpector runtime not installed"}
    report = {"schema_version": 1, "target": str(target), "personal": personal, "nvidia": nvidia,
              "nvidia_timeout_seconds": args.nvidia_timeout,
              "semantic_review": "pending", "verdict": "CAUTION",
              "auto_install_authorized": False,
              "limitations": ["Static evidence is not an approval; review target source and all findings",
                              "NVIDIA live OSV checks are unavailable in network-disabled mode",
                              "Raw snippets and messages are withheld to avoid copying secrets into reports"]}
    output.write_text(json.dumps(report, ensure_ascii=True, indent=2), encoding="utf-8")
    print(json.dumps({"report": str(output), "personal": personal["status"], "nvidia": nvidia["status"],
                      "personal_findings": len(personal.get("findings", [])),
                      "nvidia_findings": len(nvidia.get("findings", [])), "semantic_review": "pending"}))
    if any(item["status"] != "completed" for item in (personal, nvidia)):
        return 2
    return 1 if personal.get("findings") or nvidia.get("findings") else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(json.dumps({"status": "incomplete", "error_type": type(error).__name__,
                          "detail": str(error) if isinstance(error, ValueError) else "Diagnostic withheld"}))
        raise SystemExit(2)
