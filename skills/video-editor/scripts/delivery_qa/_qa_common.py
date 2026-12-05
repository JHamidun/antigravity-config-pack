"""Shared helpers of the delivery_qa gates: streams, the single subprocess call site, strict numbers, profiles, verdict, report file.

Original work for this skill.

Internal module, not a command line tool: importing it does nothing, running it prints nothing.
Every gate (validate_render.py, audio_loudness_report.py, check_subtitles.py) shares one contract:
stdout carries exactly one JSON document, stderr one summary line, exit code 0 pass / 1 fail /
2 needs_review / 3 not run (usage, input or environment problem; stdout stays empty).
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

REPORT_SCHEMA = "delivery-qa-report/1"
PROFILE_SCHEMA = "delivery-qa-profiles/1"

EXIT_PASS, EXIT_FAIL, EXIT_REVIEW, EXIT_NOT_RUN = 0, 1, 2, 3

MIN_FFMPEG = (5, 1)              # oldest FFmpeg release the gates are written and tested against
VERSION_TIMEOUT_S = 30           # `ffmpeg -version` answers at once; longer means a broken install
PROBE_TIMEOUT_S = 120            # ffprobe over one local file; a hang is a tool problem, not a long file
LONG_TIMEOUT_S = 3600            # full decode or loudness pass over a feature-length file
MAX_PROFILE_BYTES = 1 << 20      # profile sets are tiny; a bigger file is not a profile
MAX_PROBE_JSON_BYTES = 16 << 20  # ffprobe JSON of a normal file is a few KB; this stops a hostile container
STDERR_TAIL_CHARS = 600          # how much of a tool's stderr may reach the report (tags are untrusted text)
MAX_ABS_NUMBER = 10 ** 15        # larger magnitudes are never real measurements and break float formatting
MAX_STRING = 64                  # longest accepted string field of a profile (codec names, layouts)
FORBIDDEN_REPORT_DIRS = (".claude", ".agents", ".brain", ".codex")  # config trees a report must never land in

EXIT_TABLE = """\
Exit codes:
  0 pass          no errors and nothing to review
  1 fail          the artifact violates the gate, is unreadable, undecodable or silent
  2 needs_review  no errors, but a human decision or a missing reference value remains
  3 not run       usage, input or environment error; stdout is empty
"""


class QAError(Exception):
    """Base class of the conditions that end a run with exit code 3."""


class QAInputError(QAError):
    """The caller gave something unusable: bad flag, bad profile, missing or hostile path."""


class QAToolError(QAError):
    """FFmpeg or ffprobe is missing, too old, hung, or printed something unparseable."""


class QAProbeFailed(QAError):
    """FFmpeg or ffprobe ran but could not read the file: a verdict about the FILE, handled by the gates.

    stage is "probe" (ffprobe) or "measure" (an ffmpeg pass); tail is the sanitised end of the tool's stderr.
    """

    def __init__(self, message: str, tail: str = "", stage: str = "probe"):
        super().__init__(message)
        self.tail = tail
        self.stage = stage


# --------------------------------------------------------------------------- streams, text, time

def setup_streams() -> None:
    """Make stdout and stderr UTF-8 with LF line ends whatever the console code page is.

    Under cp1251 `print` of Arabic, French accents or U+0301 raises UnicodeEncodeError, and Windows
    text mode would write CRLF into the JSON.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
        except (AttributeError, ValueError, OSError):
            pass


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def one_line(text: object, limit: int = 500) -> str:
    """Single printable line: control characters become spaces, length is capped."""
    cleaned = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in str(text))
    cleaned = " ".join(cleaned.split())
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 3] + "..."


def tail(text: str, limit: int = STDERR_TAIL_CHARS) -> str:
    """Last `limit` characters of a tool's stderr with control characters replaced by spaces."""
    text = text or ""
    return "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in text[-limit:]).strip()


def excerpt(text: str, limit: int = 40) -> str:
    return text if len(text) <= limit else text[:limit]


class ArgParser(argparse.ArgumentParser):
    """argparse whose usage errors exit 3 (not 2): exit 2 is reserved for needs_review."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        kwargs.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
        super().__init__(*args, **kwargs)

    def error(self, message: str):  # noqa: D401 - argparse hook
        sys.stderr.write("ERROR: " + one_line(message) + "\n")
        sys.exit(EXIT_NOT_RUN)


# --------------------------------------------------------------------------- strict numbers and dates

_NUM_CLI = re.compile(r"[+-]?[0-9]{1,15}(?:\.[0-9]{1,15})?")
_INT_CLI = re.compile(r"[+-]?[0-9]{1,15}")
_RATIO = re.compile(r"[0-9]{1,9}(?:/[0-9]{1,9}|\.[0-9]{1,9})?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def parse_number(value, name: str, *, minimum=None, maximum=None, json_value: bool = False) -> float:
    """Finite float from a JSON number or (unless json_value) a plain CLI decimal; nothing else.

    Exponents, nan, inf, underscores, commas and booleans are refused; strings inside a JSON profile too
    (json_value=True), because a profile that says "0.3" is a typo to fix, not a number to guess.
    """
    if isinstance(value, bool):
        raise QAInputError(f"{name} must be a number, not a boolean")
    if isinstance(value, int):
        if abs(value) > MAX_ABS_NUMBER:
            raise QAInputError(f"{name} is out of range")
        result = float(value)
    elif isinstance(value, float):
        result = value
    elif isinstance(value, str) and not json_value:
        if not _NUM_CLI.fullmatch(value):
            raise QAInputError(f"{name} must be a plain decimal number such as -16 or 0.3 (got {one_line(value, 40)!r})")
        result = float(value)
    else:
        raise QAInputError(f"{name} must be a JSON number")
    if not math.isfinite(result) or abs(result) > MAX_ABS_NUMBER:
        raise QAInputError(f"{name} must be a finite number")
    if minimum is not None and result < minimum:
        raise QAInputError(f"{name} must be at least {minimum}")
    if maximum is not None and result > maximum:
        raise QAInputError(f"{name} must be at most {maximum}")
    return result


def parse_int(value, name: str, *, minimum=None, maximum=None, json_value: bool = False) -> int:
    """Integer from a JSON integer (or integral float) or, unless json_value, a plain CLI integer."""
    if isinstance(value, bool):
        raise QAInputError(f"{name} must be an integer, not a boolean")
    if isinstance(value, int):
        result = value
    elif isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            raise QAInputError(f"{name} must be a whole number")
        result = int(value)
    elif isinstance(value, str) and not json_value:
        if not _INT_CLI.fullmatch(value):
            raise QAInputError(f"{name} must be a whole number (got {one_line(value, 40)!r})")
        result = int(value)
    else:
        raise QAInputError(f"{name} must be a JSON integer")
    if abs(result) > MAX_ABS_NUMBER:
        raise QAInputError(f"{name} is out of range")
    if minimum is not None and result < minimum:
        raise QAInputError(f"{name} must be at least {minimum}")
    if maximum is not None and result > maximum:
        raise QAInputError(f"{name} must be at most {maximum}")
    return result


def parse_ratio(value, name: str) -> Fraction:
    """Positive Fraction from 'N/D', a plain decimal or a JSON number. No exponents, 32 characters at most.

    The kit built Fraction(str(value)) directly: the 10-character string 1e10000000 cost 18 s (audit F11).
    """
    if isinstance(value, bool):
        raise QAInputError(f"{name} must be a frame rate, not a boolean")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise QAInputError(f"{name} must be finite")
        text = repr(value)
    elif isinstance(value, str):
        text = value
    else:
        raise QAInputError(f"{name} must be a ratio such as 30/1 or 29.97")
    if len(text) > 32 or not _RATIO.fullmatch(text):
        raise QAInputError(f"{name} must be a ratio such as 30/1 or 29.97 (got {one_line(text, 40)!r})")
    if "/" in text:
        numerator, denominator = text.split("/")
        if int(denominator) == 0:
            raise QAInputError(f"{name} has a zero denominator")
        result = Fraction(int(numerator), int(denominator))
    else:
        result = Fraction(text)
    if result <= 0:
        raise QAInputError(f"{name} must be greater than zero")
    return result


def ratio_or_none(value) -> Fraction | None:
    """Tolerant variant for ffprobe output ('0/0' is normal for streams without a frame rate)."""
    try:
        return parse_ratio(value, "ratio")
    except QAInputError:
        return None


def safe_float(value) -> float | None:
    """ffprobe prints numbers as strings ('6.000000', 'N/A'): finite float or None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
    elif isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,15})?", value.strip()):
        result = float(value)
    else:
        return None
    return result if math.isfinite(result) else None


def safe_int(value) -> int | None:
    number = safe_float(value)
    return None if number is None or number != int(number) else int(number)


def token(value, limit: int = MAX_STRING) -> str | None:
    """Short ffprobe label (codec, pixel format, layout) kept only if it looks like a label, never free text."""
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_:.,/+()\- ]{1,%d}" % limit, value):
        return value
    return None


def round3(value):
    return None if value is None else round(value, 3)


def valid_date(value) -> bool:
    try:
        parse_date(value, "date")
    except QAInputError:
        return False
    return True


def parse_date(value, name: str) -> datetime.date:
    """YYYY-MM-DD, a real calendar date, not later than today (local or UTC, whichever is later)."""
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        raise QAInputError(f"{name} must be a date written YYYY-MM-DD")
    try:
        result = datetime.date.fromisoformat(value)
    except ValueError:
        raise QAInputError(f"{name} is not a real calendar date") from None
    today = max(datetime.date.today(), datetime.datetime.now(datetime.timezone.utc).date())
    if result > today:
        raise QAInputError(f"{name} is in the future")
    return result


# --------------------------------------------------------------------------- paths

def refuse_unc(value) -> str:
    """Refuse a network path by its spelling alone, before any filesystem call can contact the share."""
    try:
        text = os.fspath(value)
    except TypeError:
        raise QAInputError("path must be text") from None
    if not isinstance(text, str):
        raise QAInputError("path must be text")
    if "\0" in text:
        raise QAInputError("path contains a NUL character")
    if len(text) >= 2 and text[0] in "\\/" and text[1] in "\\/":
        raise QAInputError(f"network (UNC) paths are not accepted: {one_line(text, 120)}")
    return text


def lexical_resolve(value) -> Path:
    """Absolute normalised path without requiring it to exist."""
    text = refuse_unc(value)
    try:
        resolved = Path(text).resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        raise QAInputError(f"cannot resolve path: {one_line(exc, 120)}") from None
    if len(str(resolved)) >= 2 and str(resolved)[:2] in ("\\\\", "//"):
        raise QAInputError(f"path resolves to a network location: {one_line(resolved, 120)}")
    return resolved


def safe_input_path(value) -> Path:
    """Existing regular file as an absolute path. A leading dash cannot become an option afterwards."""
    resolved = lexical_resolve(value)
    if not resolved.exists():
        raise QAInputError(f"file not found: {one_line(resolved, 200)}")
    if not resolved.is_file():
        raise QAInputError(f"not a regular file: {one_line(resolved, 200)}")
    return resolved


def _norm(path: Path) -> str:
    return os.path.normcase(str(path))


def _inside(child: Path, parent: Path) -> bool:
    c = [os.path.normcase(p) for p in child.parts]
    p = [os.path.normcase(x) for x in parent.parts]
    return len(c) > len(p) and c[: len(p)] == p


# --------------------------------------------------------------------------- tools

_TOOLS: dict[str, dict] = {}


def _find_tool(name: str) -> str | None:
    """Absolute path of an executable on PATH, ignoring the current directory and relative entries.

    shutil.which adds the current directory first on Windows unless NoDefaultCurrentDirectoryInExePath is set
    (it is on the owner's machine, not everywhere): a planted ffmpeg.exe next to the video would then run.
    """
    suffixes = (".exe", ".com") if os.name == "nt" else ("",)
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry or not os.path.isabs(entry):
            continue
        for suffix in suffixes:
            candidate = os.path.join(entry, name + suffix)
            if os.path.isfile(candidate) and (os.name == "nt" or os.access(candidate, os.X_OK)):
                return os.path.abspath(candidate)
    return None


def run_tool(argv: list[str], *, timeout: int, label: str) -> tuple[int, str, str]:
    """The ONLY subprocess call site: list argv, no shell, no stdin, UTF-8 with replacement, mandatory timeout.

    FFmpeg writes UTF-8 even on a cp1251 Windows; the locale codec would crash on a name or tag with U+0418
    (audit: 10 of 13 kit scripts did). On timeout the child is killed.
    """
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise QAToolError(f"{label} did not finish within {timeout} s and was stopped") from None
    except OSError as exc:
        raise QAToolError(f"{label} could not be started: {exc.strerror or exc.__class__.__name__}") from None
    return done.returncode, done.stdout or "", done.stderr or ""


def _probe_tool(name: str) -> dict:
    if name in _TOOLS:
        return _TOOLS[name]
    info = {"name": name, "path": _find_tool(name), "version": None, "tuple": None}
    if info["path"]:
        rc, out, err = run_tool([info["path"], "-hide_banner", "-version"], timeout=VERSION_TIMEOUT_S, label=f"{name} -version")
        first = (out or err).splitlines()[0] if (out or err).strip() else ""
        numeric = re.search(r"version\s+[nN]?([0-9]{1,3})\.([0-9]{1,3})(?:\.([0-9]{1,3}))?", first)
        word = re.search(r"version\s+(\S{1,64})", first)
        if numeric:
            parts = tuple(int(g) if g else 0 for g in numeric.groups())
            info["tuple"] = parts
            info["version"] = ".".join(str(x) for x in parts) if numeric.group(3) else f"{parts[0]}.{parts[1]}"
        elif word:
            info["version"] = one_line(word.group(1), 64)
        if rc != 0:
            info["path"], info["version"], info["tuple"] = None, None, None
    _TOOLS[name] = info
    return info


def require_tools(names, min_version=MIN_FFMPEG) -> dict:
    """Preflight of ONLY the tools this run uses: present, answers -version, FFmpeg 5.1 or newer.

    Returns {"version": str, "unparsed": bool}; the version is ffmpeg's when ffmpeg is used, else ffprobe's.
    A git build whose version has no number (N-12345-gabcdef) passes and is flagged unparsed.
    """
    names = list(names)
    found, ok, unparsed = [], True, False
    for name in names:
        info = _probe_tool(name)
        if not info["path"]:
            found.append(f"{name} not found")
            ok = False
        elif info["tuple"] is None:
            found.append(f"{name} {info['version'] or 'unknown version'}")
            unparsed = True
        elif info["tuple"][:2] < tuple(min_version):
            found.append(f"{name} {info['version']}")
            ok = False
        else:
            found.append(f"{name} {info['version']}")
    if not ok:
        needs = "ffmpeg 5.1+ and ffprobe are" if len(names) > 1 else f"{names[0]} 5.1+ is"
        raise QAToolError(f"{needs} required (found: {', '.join(found)})")
    main_tool = "ffmpeg" if "ffmpeg" in names else names[0]
    return {"version": _TOOLS[main_tool]["version"], "unparsed": unparsed}


def tool_path(name: str) -> str:
    info = _probe_tool(name)
    if not info["path"]:
        raise QAToolError(f"{name} is not available")
    return info["path"]


def ffprobe_json(path) -> dict:
    """Streams and format of one file as parsed JSON. Raises QAProbeFailed when ffprobe cannot read the file."""
    argv = [tool_path("ffprobe"), "-hide_banner", "-v", "error", "-protocol_whitelist", "file",
            "-show_streams", "-show_format", "-of", "json", "-i", str(Path(path))]
    rc, out, err = run_tool(argv, timeout=PROBE_TIMEOUT_S, label="ffprobe")
    if rc != 0:
        raise QAProbeFailed("ffprobe could not read the file", tail(err))
    if len(out) > MAX_PROBE_JSON_BYTES:
        raise QAToolError("ffprobe printed an unreasonably large answer")
    try:
        data = json.loads(out)
    except (ValueError, RecursionError):
        raise QAProbeFailed("ffprobe printed invalid JSON", "") from None
    if not isinstance(data, dict):
        raise QAProbeFailed("ffprobe printed an unexpected document", "")
    return data


# --------------------------------------------------------------------------- profiles

def _refuse_constant(constant: str):
    raise ValueError(f"JSON constant {constant} is not allowed")


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def load_profile_set(path, kind: str) -> dict:
    """Read and structurally check a profile set file of ONE kind (loudness, render, subtitle)."""
    resolved = safe_input_path(path)
    try:
        with open(resolved, "rb") as handle:
            raw = handle.read(MAX_PROFILE_BYTES + 1)
    except OSError as exc:
        raise QAInputError(f"profile file cannot be read: {one_line(exc.strerror or exc, 120)}") from None
    if len(raw) > MAX_PROFILE_BYTES:
        raise QAInputError("profile file is larger than 1 MiB")
    try:
        data = json.loads(raw.decode("utf-8-sig"), parse_constant=_refuse_constant, object_pairs_hook=_no_duplicate_keys)
    except UnicodeDecodeError:
        raise QAInputError("profile file is not UTF-8") from None
    except (ValueError, RecursionError) as exc:
        raise QAInputError(f"profile file is not valid JSON: {one_line(exc, 120)}") from None
    if not isinstance(data, dict):
        raise QAInputError("profile file must contain a JSON object")
    if data.get("schema") != PROFILE_SCHEMA:
        raise QAInputError(f"profile file schema must be {PROFILE_SCHEMA}")
    if data.get("kind") != kind:
        raise QAInputError(f"profile set is of kind {one_line(data.get('kind'), 30)!r}, expected {kind!r}")
    profiles = data.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        raise QAInputError("profile file has no profiles")
    data["_resolved_file"] = str(resolved)
    return data


def pick_profile(profile_set: dict, name) -> dict:
    """One named profile; an unknown name lists the available ones."""
    profiles = profile_set["profiles"]
    if not isinstance(name, str) or not name:
        raise QAInputError("--profile-name is required with --profile")
    if name not in profiles:
        raise QAInputError(f"unknown profile name {one_line(name, 60)!r}; available: {', '.join(sorted(profiles))}")
    profile = profiles[name]
    if not isinstance(profile, dict):
        raise QAInputError(f"profile {name!r} must be a JSON object")
    return profile


def profile_block(profile_set: dict, name: str, profile: dict, kind: str) -> dict:
    """The `profile` envelope key: where the numbers come from and whether that is documented.

    complete = spec_source is non-empty text AND checked_at is a real date not in the future.
    An invalid or missing date makes the metadata incomplete; it does not stop the run.
    """
    spec_kind = profile.get("spec_kind", "")
    if spec_kind not in ("house", "published", "template"):
        raise QAInputError(f"profile {name!r}: spec_kind must be house, published or template")
    spec_source = profile.get("spec_source", "")
    checked_at = profile.get("checked_at", "")
    if not isinstance(spec_source, str) or not isinstance(checked_at, str):
        raise QAInputError(f"profile {name!r}: spec_source and checked_at must be text")
    return {
        "file": profile_set["_resolved_file"], "name": name, "kind": kind, "spec_kind": spec_kind,
        "spec_source": spec_source, "checked_at": checked_at,
        "complete": bool(spec_source.strip()) and valid_date(checked_at),
    }


def json_object(value, name: str) -> dict:
    """A profile section that may be absent or null; anything but an object is an input error."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise QAInputError(f"{name} must be a JSON object")
    return value


def json_text(value, name: str):
    """Optional short label from a profile ('' counts as unset)."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > MAX_STRING or any(ord(ch) < 32 for ch in value):
        raise QAInputError(f"{name} must be a short text")
    return value


# --------------------------------------------------------------------------- report, verdict, files

def entry(code: str, message: str, **extra) -> dict:
    result = {"code": code, "message": message}
    result.update(extra)
    return result


def new_report(tool: str, file, *, ffmpeg_version=None, profile=None) -> dict:
    """Envelope head; the gate adds its own keys, then close_report adds checks/errors/review/notes/limits."""
    return {"schema": REPORT_SCHEMA, "tool": tool, "verdict": None, "exit_code": None,
            "generated_at": utc_now(), "file": str(file), "ffmpeg_version": ffmpeg_version, "profile": profile}


def finish(report: dict) -> dict:
    """The single verdict function: errors give fail, else review gives needs_review, else pass."""
    if report["errors"]:
        report["verdict"], report["exit_code"] = "fail", EXIT_FAIL
    elif report["review"]:
        report["verdict"], report["exit_code"] = "needs_review", EXIT_REVIEW
    else:
        report["verdict"], report["exit_code"] = "pass", EXIT_PASS
    return report


def close_report(report: dict, *, checks: dict, errors: list, review: list, notes: list, limits: str) -> dict:
    report.update(checks=checks, errors=errors, review=review, notes=notes, limits=limits)
    return finish(report)


def render_json(report: dict) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def summary_line(report: dict) -> str:
    return (f"{report['tool'].upper()}: {report['verdict'].upper()} errors={len(report['errors'])} "
            f"review={len(report['review'])} notes={len(report['notes'])}")


def emit(report: dict) -> int:
    """One JSON document on stdout, one summary line on stderr, returns the exit code."""
    text = render_json(report)
    sys.stdout.write(text)
    sys.stdout.flush()
    sys.stderr.write(summary_line(report) + "\n")
    sys.stderr.flush()
    return report["exit_code"]


def not_run(message: object) -> int:
    sys.stderr.write("ERROR: " + one_line(message) + "\n")
    sys.stderr.flush()
    return EXIT_NOT_RUN


def internal_error(exc: BaseException) -> int:
    sys.stderr.write(f"ERROR: internal error: {type(exc).__name__}: {one_line(exc, 300)}\n")
    if os.environ.get("DELIVERY_QA_DEBUG") == "1":
        import traceback
        traceback.print_exc()
    sys.stderr.flush()
    return EXIT_NOT_RUN


def prepare_report_path(value, *, inputs, force: bool) -> Path:
    """Validate --report BEFORE any work: no network path, not an input, not in a config tree, no silent overwrite."""
    target = lexical_resolve(value)
    wanted = {_norm(Path(p)) for p in inputs if p}
    if _norm(target) in wanted:
        raise QAInputError("--report must not be one of the input files")
    # A config tree may be a junction to another drive: compare the path as typed AND as resolved.
    spelled = Path(os.path.abspath(os.fspath(value)))
    home = Path.home()
    for name in FORBIDDEN_REPORT_DIRS:
        for parent in {home / name, (home / name).resolve()}:
            if _inside(target, parent) or _inside(spelled, parent):
                raise QAInputError(f"--report must not be written inside ~/{name}")
    if target.is_dir():
        raise QAInputError("--report names a directory")
    if target.exists() and not force:
        raise QAInputError("report file already exists; use --force to replace it")
    return target


def write_report(path: Path, report: dict, *, force: bool) -> None:
    """Atomic write: temp file beside the target, flush, fsync, os.replace; a failure leaves no temp file.

    Always UTF-8 with LF: a PowerShell 5.1 `>` redirect would write UTF-16 and overwrite silently.
    """
    path = Path(path)
    if path.exists() and not force:
        raise QAInputError("report file already exists; use --force to replace it")
    text = render_json(report)
    temp = path.with_name(path.name + f".tmp-{os.getpid()}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(temp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except OSError as exc:
        _discard(temp)
        raise QAToolError(f"report could not be written: {one_line(exc.strerror or exc, 120)}") from None
    except BaseException:
        _discard(temp)
        raise


def _discard(path: Path) -> None:
    try:
        Path(path).unlink()
    except OSError:
        pass
