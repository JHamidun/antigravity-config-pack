#!/usr/bin/env python3
"""Executable specification of the delivery_qa gates: the real CLIs run as black boxes where the kit crashes.

Original work for this skill.

Why it exists: the owner's settings.json sets PYTHONUTF8=1 and PYTHONIOENCODING=utf-8 for every child, so a
test run "without -X utf8" is still UTF-8 and can never catch the cp1251 crash (the measurer hid the defect).
This selftest launches the gates with `-X utf8=0` and a cleaned environment (the machine's real code page,
1251), checks that this trap is really armed (E00, E01), grades loudness against an analytic oracle (a stereo
997 Hz sine at peak P dBFS reads P LUFS), and exits 1 if anything is off, including its own arming.

It does not import the gates (only L16 does, on purpose): a mutated copy of a gate must fail here, not inside
the test machinery.
"""
from __future__ import annotations

import argparse
import ast
import concurrent.futures
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata

sys.dont_write_bytecode = True  # no __pycache__ inside the skill folder
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent                   # .../video-editor/scripts/delivery_qa
SKILL_DIR = HERE.parents[1]                              # .../video-editor
SKILLS = HERE.parents[2]                                 # .../skills (siblings: video-montage, sketch-course-video ...)
TEMPLATES = SKILL_DIR / "templates" / "delivery_qa"

SUITES = ("encoding", "parity", "render", "loudness", "subtitles", "wiring", "docs")
CLI_NAMES = ("validate_render.py", "audio_loudness_report.py", "check_subtitles.py")
EXPECTED_SCRIPTS = {"_qa_common.py", "validate_render.py", "audio_loudness_report.py", "check_subtitles.py", "selftest.py"}
REQUIRED_TEMPLATES = {"loudness-profiles.json", "render-profiles.json", "subtitle-profiles.json"}
OPTIONAL_TEMPLATES = {"rights-clearance-register.csv", "public-export-privacy-checklist.md"}  # owned by the docs worker
ENVELOPE_KEYS = ("schema", "tool", "verdict", "exit_code", "generated_at", "file", "ffmpeg_version", "profile",
                 "checks", "errors", "review", "notes", "limits")
VERDICTS = {0: "pass", 1: "fail", 2: "needs_review"}

WATCHDOG_S = 300       # hard budget for the whole run; children are killed and the run fails when it is spent
MIN_FREE_MB = 300      # C: ran out of space on 2026-10-12; fixtures need well under this, so refuse early
POOL_WORKERS = 6       # independent black-box runs in parallel; each child is light (one probe, one decode)

NAME_RU = "\u0418\u0432\u0430\u043d \u0442\u0435\u0441\u0442"   # 'Ivan test' in Cyrillic: U+0418 is byte D0 98, 0x98 is a hole in cp1251
NAME_AR = "\u0641\u064a\u062f\u064a\u0648 \u00e9"                 # Arabic word plus e acute
SRT_AR = "\u062a\u0631\u062c\u0645\u0629 \u00e9"                  # Arabic word plus e acute (subtitle name)
ARABIC_21 = "\u0627\u0628\u062a\u062b\u062c\u062d\u062e\u062f\u0630\u0631\u0632\u0633\u0634\u0635\u0636\u0637\u0638\u0639\u063a\u0641\u0642"  # 21 letters

DROP_FROM_CHILD_ENV = {"PYTHONUTF8", "PYTHONIOENCODING", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONHOME", "DELIVERY_QA_DEBUG"}
PLAIN = [sys.executable, "-X", "utf8=0", "-B"]          # script launched as a file, cp1251 locale
ISO = [sys.executable, "-X", "utf8=0", "-I", "-B"]      # isolated mode: the script folder is NOT on sys.path


class Fail(Exception):
    """A scenario assertion failed."""


class Skip(Exception):
    """A scenario cannot run for a documented reason."""


REGISTRY: list[dict] = []


def scenario(suite: str, sid: str, title: str, *, serial: bool = False, last: bool = False):
    """Register a scenario. serial: runs in the main thread before the pool; last: runs after everything, on every run."""
    def register(fn):
        REGISTRY.append({"suite": suite, "id": sid, "title": title, "fn": fn, "serial": serial, "last": last})
        return fn
    return register


def need(condition, message: str) -> None:
    if not condition:
        raise Fail(message)


def near(value, target: float, tolerance: float, what: str) -> None:
    need(isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value - target) <= tolerance,
         f"{what} is {value!r}, expected {target} +-{tolerance}")


def codes(entries) -> list:
    return [e.get("code") for e in entries]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def today() -> str:
    return datetime.date.today().isoformat()


def refuse_json_constant(constant: str):
    raise ValueError(f"JSON constant {constant} in output")


class Run:
    """One finished child: raw bytes, so that a non-UTF-8 byte is a visible failure and not a silent replacement."""

    def __init__(self, rc: int, out: bytes, err: bytes, seconds: float, argv: list):
        self.rc, self.out, self.err, self.seconds, self.argv = rc, out, err, seconds, argv
        self.d: dict | None = None

    def text(self, which: str) -> str:
        data = self.out if which == "out" else self.err
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise Fail(f"{which} is not strict UTF-8 (byte {exc.start}: {data[max(0, exc.start - 8):exc.start + 8]!r})") from None

    def json(self) -> dict:
        try:
            document = json.loads(self.text("out"), parse_constant=refuse_json_constant)
        except ValueError as exc:
            raise Fail(f"stdout is not one strict JSON document: {exc}") from None
        need(isinstance(document, dict), "stdout JSON is not an object")
        return document


class Ctx:
    """Run folder, child environment, fixture builders and the one place that launches children."""

    def __init__(self, base: Path, deadline: float):
        self.base = base
        self.fx, self.prof, self.srt = base / "fx", base / "profiles", base / "srt"
        self.out_root, self.cwd, self.tmp = base / "out", base / "cwd", base / "tmp"
        for folder in (self.fx, self.prof, self.srt, self.out_root, self.cwd, self.tmp):
            folder.mkdir(parents=True, exist_ok=True)
        self.env = {k: v for k, v in os.environ.items() if k not in DROP_FROM_CHILD_ENV}
        self.env.update({"PYTHONDONTWRITEBYTECODE": "1", "TEMP": str(self.tmp), "TMP": str(self.tmp)})
        self.deadline = deadline
        self.watchdog_s = round(deadline - time.monotonic())
        self.fixture_state: dict[str, tuple[str, int]] = {}
        self.notes: list[str] = []
        self.oracle_ok = True

    # -- plumbing
    def budget(self, cap: float) -> float:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise Fail(f"watchdog: the {self.watchdog_s} s budget is spent (a loaded machine: raise it with --watchdog)")
        return max(1.0, min(cap, remaining))

    def new_dir(self, name: str) -> Path:
        folder = self.out_root / name
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def instant_limit(self, floor: float) -> float:
        """Seconds an 'instant' answer may take: the contract's floor, or - on a loaded machine - three bare interpreter
        starts plus a second. A script with a heavy import is slow relative to the interpreter on any machine."""
        samples = []
        for _ in range(2):
            started = time.monotonic()
            self.run([sys.executable, "-I", "-B", "-c", "pass"], timeout=60)
            samples.append(time.monotonic() - started)
        return max(floor, 3 * min(samples) + 1.0)

    def mini_tree(self, name: str) -> Path:
        """A throw-away copy of the gates, their profiles and review_cut.py in the real relative layout; returns its skills/ root."""
        root = self.out_root / name / "skills"
        qa_dir = root / "video-editor" / "scripts" / "delivery_qa"
        templates = root / "video-editor" / "templates" / "delivery_qa"
        qa_dir.mkdir(parents=True, exist_ok=True)
        templates.mkdir(parents=True, exist_ok=True)
        for path in HERE.glob("*.py"):
            if path.name != "selftest.py":
                shutil.copyfile(path, qa_dir / path.name)
        for path in TEMPLATES.glob("*.json"):
            shutil.copyfile(path, templates / path.name)
        review_cut = SKILLS / "video-montage" / "scripts" / "review_cut.py"
        if review_cut.is_file():
            (root / "video-montage" / "scripts").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(review_cut, root / "video-montage" / "scripts" / "review_cut.py")
        return root

    def run(self, argv: list, *, cwd: Path | None = None, timeout: float = 120, env: dict | None = None) -> Run:
        started = time.monotonic()
        limit = self.budget(timeout)
        try:
            done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, env=env or self.env,
                                  cwd=str(cwd or self.cwd), timeout=limit)
        except subprocess.TimeoutExpired:
            what = "" if limit >= timeout else " (all that was left of the run budget)"
            raise Fail(f"a child did not finish within {limit:.0f} s{what}: {' '.join(map(str, argv[-3:]))}") from None
        return Run(done.returncode, done.stdout, done.stderr, time.monotonic() - started, argv)

    def cli(self, script: str, args: list, *, mode: str = "plain", cwd: Path | None = None, timeout: float = 120,
            env: dict | None = None) -> Run:
        launcher = PLAIN if mode == "plain" else ISO
        return self.run(launcher + [str(HERE / script)] + [str(a) for a in args], cwd=cwd, timeout=timeout, env=env)

    def go(self, script: str, args: list, rc: int, **kw) -> Run:
        """Run a gate and check the contract every run must obey: exit code, one JSON on stdout, one line on stderr."""
        r = self.cli(script, args, **kw)
        err = r.text("err")
        need("Traceback" not in err, f"{script}: Traceback on stderr: {err[-200:]!r}")
        need(r.rc == rc, f"{script} {' '.join(map(str, args))[:90]}: exit {r.rc}, expected {rc}; stderr {err.strip()[:160]!r}")
        if rc == 3:
            need(r.out == b"", f"{script}: stdout is not empty on exit 3")
            need(err.startswith("ERROR:"), f"{script}: stderr does not start with ERROR: {err[:80]!r}")
            return r
        document = r.json()
        tool = script[:-3]
        lines = err.splitlines()
        need(len(lines) == 1 and lines[0].startswith(tool.upper() + ":"), f"{script}: stderr is not one summary line: {err!r}")
        need(all(k in document for k in ENVELOPE_KEYS), f"{script}: envelope keys missing: {[k for k in ENVELOPE_KEYS if k not in document]}")
        need(document["tool"] == tool and document["schema"] == "delivery-qa-report/1", f"{script}: wrong tool or schema")
        need(document["exit_code"] == rc and document["verdict"] == VERDICTS[rc], f"{script}: verdict {document['verdict']!r} does not match exit {rc}")
        for bucket in ("errors", "review", "notes"):
            need(all(isinstance(e.get("code"), str) and isinstance(e.get("message"), str) for e in document[bucket]),
                 f"{script}: an entry of {bucket} lacks code or message")
        need(isinstance(document["limits"], str) and document["limits"], f"{script}: limits is empty")
        r.d = document
        return r

    def parallel(self, jobs: list, workers: int = POOL_WORKERS) -> list:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(job) for job in jobs]
            return [f.result() for f in futures]

    # -- fixtures
    def ffmpeg(self, args: list) -> None:
        done = self.run(["ffmpeg", "-nostdin", "-v", "error"] + args, timeout=180)  # no -y: the run folder is fresh, an overwrite would be a bug
        need(done.rc == 0, f"fixture build failed: ffmpeg ... {' '.join(map(str, args[-2:]))}: {done.err.decode('utf-8', 'replace')[-300:]}")

    def build_fixtures(self) -> None:
        def tone(db: float, seconds, layout: str = "stereo") -> str:
            amp = f"{10 ** (db / 20):.10f}"
            channels = 2 if layout == "stereo" else 1
            return "aevalsrc=" + "|".join([f"{amp}*sin(2*PI*997*t)"] * channels) + f":s=48000:d={seconds}:c={layout}"

        def tsrc(size: str, rate: int | str, seconds) -> str:
            return f"testsrc2=size={size}:rate={rate}:duration={seconds}"

        fx = self.fx
        h264 = ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
        lavfi = lambda expr: ["-f", "lavfi", "-i", expr]  # noqa: E731
        jobs = [
            lambda: self.ffmpeg(lavfi(tsrc("1280x720", 30, 6)) + lavfi(tone(-23, 6)) + h264 + ["-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-shortest", str(fx / "A.mp4")]),
            lambda: self.ffmpeg(lavfi(tsrc("720x1280", 25, 4)) + ["-an"] + h264 + ["-movflags", "+faststart", str(fx / "B.mp4")]),
            lambda: self.ffmpeg(lavfi(tsrc("640x360", 30, 6)) + ["-vf", "select='not(mod(n,3))+not(mod(n,7))'", "-fps_mode", "vfr"] + h264 + [str(fx / "vfr.mp4")]),
            lambda: self.ffmpeg(lavfi(tsrc("640x360", 30, 2)) + ["-vf", "setsar=4/3"] + h264 + [str(fx / "sar.mp4")]),
            lambda: self.ffmpeg(lavfi(tsrc("640x360", 30, 6)) + lavfi(tone(-23, 4)) + h264 + ["-c:a", "aac", str(fx / "avd.mp4")]),
            lambda: self.ffmpeg(lavfi(tsrc("320x180", 25, 3)) + lavfi("anullsrc=r=48000:cl=stereo") + ["-t", "3"] + h264 + ["-c:a", "aac", str(fx / "silent.mp4")]),
            # constant 30 fps with a 1/1000 track time scale: ffprobe prints an odd average next to r_frame_rate 30/1 (review F-02)
            lambda: self.ffmpeg(lavfi(tsrc("360x640", 30, 7)) + lavfi(tone(-23, 7)) + ["-frames:v", "181", "-video_track_timescale", "1000"] + h264
                                + ["-c:a", "aac", "-shortest", str(fx / "ms30.mp4")]),
            lambda: self.ffmpeg(lavfi(tsrc("640x360", "30000/1001", 2)) + lavfi(tone(-23, 2)) + h264 + ["-c:a", "aac", "-shortest", str(fx / "ntsc.mp4")]),
            lambda: self.ffmpeg(lavfi(tsrc("320x180", 25, 4)) + lavfi("sine=frequency=440:sample_rate=48000:duration=4") + lavfi(tone(-23, 4))
                                + ["-map", "0:v", "-map", "1:a", "-map", "2:a"] + h264 + ["-c:a", "aac", "-b:a", "128k", str(fx / "two_audio.mp4")]),
        ]
        for name, db, seconds in (("L-23", -23, 6), ("L-14", -14, 6), ("L-16", -16, 6), ("L-16.3", -16.3, 6), ("HOT", -0.5, 6), ("SHORT", -23, 0.2)):
            jobs.append(lambda n=name, d=db, s=seconds: self.ffmpeg(lavfi(tone(d, s)) + ["-c:a", "pcm_f32le", str(fx / f"{n}.wav")]))
        self.parallel(jobs, workers=8)
        self.ffmpeg(["-display_rotation", "90", "-i", str(fx / "A.mp4"), "-c", "copy", str(fx / "R.mp4")])
        self.ffmpeg(["-i", str(fx / "avd.mp4"), "-c", "copy", str(fx / "avd.mkv")])  # Matroska states no per-stream duration (review F-01)
        # two ADTS segments with different sample rates glued together: ffmpeg rebuilds the filter graph and prints two ebur128 summaries (review F-04)
        self.ffmpeg(lavfi("sine=frequency=997:sample_rate=44100:duration=2") + ["-c:a", "aac", "-f", "adts", str(fx / "part1.aac")])
        self.ffmpeg(lavfi(tone(-16, 2)) + ["-c:a", "aac", "-f", "adts", str(fx / "part2.aac")])
        (fx / "mixed.aac").write_bytes((fx / "part1.aac").read_bytes() + (fx / "part2.aac").read_bytes())
        (fx / "part1.aac").unlink()
        (fx / "part2.aac").unlink()
        for name in (NAME_RU + ".mp4", NAME_AR + ".mp4", "-x.mp4"):  # byte copies made by Python, never by a shell
            shutil.copyfile(fx / "A.mp4", fx / name)
        data = (fx / "A.mp4").read_bytes()
        (fx / "broken.mp4").write_bytes(data[: len(data) * 6 // 10])
        (fx / "notmedia.mp4").write_text("hello\n", encoding="utf-8")
        self.fixture_state = {p.name: (sha256(p), p.stat().st_mtime_ns) for p in sorted(fx.iterdir()) if p.is_file()}

    def write_profiles(self) -> None:
        stamp = today()

        def put(name: str, kind: str, profiles: dict) -> None:
            (self.prof / name).write_text(json.dumps({"schema": "delivery-qa-profiles/1", "kind": kind, "profiles": profiles}, indent=1),
                                          encoding="utf-8")

        def render(wide: int, high: int, **over) -> dict:
            profile = {"description": "selftest", "spec_kind": "house", "spec_source": "selftest fixture", "checked_at": stamp,
                       "required_checks": {"duration": True, "video": ["codec_name", "width", "height", "frame_rate"], "audio": ["codec_name", "sample_rate_hz"]},
                       "values": {"video": {"codec_name": "h264", "width": wide, "height": high, "frame_rate": "30/1"},
                                  "audio": {"required": True, "codec_name": "aac", "sample_rate_hz": 48000},
                                  "duration_seconds": {"minimum": 5.9, "maximum": 6.1}}}
            profile["values"]["video"].update(over)
            return profile

        template = json.loads((TEMPLATES / "render-profiles.json").read_text(encoding="utf-8"))["profiles"]["template"]
        ntsc_ok, ntsc_wrong = render(640, 360, frame_rate="29.97"), render(640, 360)
        for profile in (ntsc_ok, ntsc_wrong):
            profile["values"]["duration_seconds"] = {"minimum": 1.9, "maximum": 2.1}
        put("sel-render.json", "render", {"sel-A-match": render(1280, 720), "sel-A-wrong-size": render(1920, 1080), "sel-empty": template,
                                          "sel-portrait-30": render(360, 640), "sel-ntsc-decimal": ntsc_ok, "sel-ntsc-wrong": ntsc_wrong})
        put("sel-hostile.json", "render", {"fr-exponent": render(1280, 720, frame_rate="1e10000000"), "fr-zero": render(1280, 720, frame_rate="30/0"),
                                           "width-string": render(1280, 720, width="1280"), "width-bool": render(1280, 720, width=True)})

        def loud(target, tolerance, enforce, ceiling=None, source="selftest fixture"):
            return {"description": "selftest", "spec_kind": "house", "spec_source": source, "checked_at": stamp,
                    "values": {"integrated_lufs": target, "true_peak_max_dbtp": ceiling, "loudness_range_max_lu": None},
                    "tolerance": {"integrated_lufs": tolerance}, "enforce": enforce}

        put("sel-loud.json", "loudness", {
            "sel-oracle-pass": loud(-23.0, 0.3, ["integrated_lufs", "true_peak"], ceiling=-1.0),
            "sel-null-tol": loud(-14.0, None, ["integrated_lufs"]),
            "sel-no-meta": loud(-23.0, 0.3, ["integrated_lufs"], source=""),
            "sel-no-enforce": loud(-23.0, 0.3, []),
            "sel-adv": loud(-23.0, 0.3, ["integrated_lufs"], ceiling=-30.0),
            "sel-bad-tol-string": loud(-23.0, "0.3", ["integrated_lufs"]),
        })
        none = {k: None for k in ("max_characters_per_second", "max_characters_per_line", "max_lines", "min_cue_duration_seconds",
                                  "max_cue_duration_seconds", "max_cue_overlap_seconds")}
        strict = dict(none, max_characters_per_second=10, max_characters_per_line=20, max_lines=2, min_cue_duration_seconds=0.8,
                      max_cue_duration_seconds=6, max_cue_overlap_seconds=0.2)

        def sub(values, source="selftest fixture"):
            return {"description": "selftest", "locale": "ru", "caption_type": "subtitles", "spec_kind": "house",
                    "spec_source": source, "checked_at": stamp, "values": values}

        put("sel-sub.json", "subtitle", {"sel-sub-strict": sub(strict), "sel-sub-empty": sub(none, source="")})

    def write_subtitles(self) -> None:
        def stamp_of(sec: float) -> str:
            ms = round(sec * 1000)
            hours, rest = divmod(ms, 3600000)
            minutes, rest = divmod(rest, 60000)
            seconds, millis = divmod(rest, 1000)
            return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"

        def srt(cues, *, bom=False, crlf=False, encoding="utf-8") -> bytes:
            blocks = [f"{i}\n{stamp_of(a)} --> {stamp_of(b)}\n{text}\n" for i, (a, b, text) in enumerate(cues, 1)]
            body = "\n".join(blocks)
            if crlf:
                body = body.replace("\n", "\r\n")
            return (b"\xef\xbb\xbf" if bom else b"") + body.encode(encoding)

        s = self.srt
        clean_ru = srt([(0, 2, "\u041f\u0440\u0438\u0432\u0435\u0442, \u044d\u0442\u043e \u0442\u0435\u0441\u0442."),
                        (2.5, 4.5, "\u0412\u0442\u043e\u0440\u0430\u044f \u0441\u0442\u0440\u043e\u043a\u0430 \u0441\u0443\u0431\u0442\u0438\u0442\u0440\u043e\u0432."),
                        (5, 5.9, "\u041a\u043e\u043d\u0435\u0446.")], bom=True, crlf=True)
        (s / "clean_ru.srt").write_bytes(clean_ru)
        (s / "clean_ar.srt").write_bytes(srt([(0, 2, "\u0645\u064e\u0631\u0652\u062d\u064e\u0628\u064b\u0627 \u0628\u0650\u0643\u064f\u0645\u0652"),
                                              (2.5, 4.5, "\u200f\u0643\u064e\u064a\u0652\u0641\u064e \u062d\u064e\u0627\u0644\u064f\u0643\u061f")], bom=True, crlf=True))
        french = "O\u00f9 \u00eates-vous all\u00e9 ?\nTr\u00e8s bien, merci."
        (s / "fr_nfc.srt").write_bytes(srt([(0, 3, unicodedata.normalize("NFC", french))]))
        (s / "fr_nfd.srt").write_bytes(srt([(0, 3, unicodedata.normalize("NFD", french))]))
        defect = [(0, 3, "ABCDEFGHIJKLMNOPQRSTU"), (4, 5, "abcdefghijklmno"), (6, 9, "aa\nbb\ncc"), (10, 10.5, "ok"),
                  (12, 19, "ok"), (20, 22, "ab cd ef"), (21.5, 23.5, "gh ij kl")]
        (s / "defect_threshold.srt").write_bytes(srt(defect))
        structure = ("1\n00:00:00,000 --> 00:00:01,000\nok\n\n2\n00:00:03,000 --> 00:00:02,000\nx\n\n3\n00:00:04,000 --> 00:00:05,000\n<i></i>\n\n"
                     "4\n00:00:03,500 --> 00:00:04,500\ny\n\n5\n00:00:61,000 --> 00:00:62,000\nz\n\n6\nnot a timing line\nw\n\n"
                     "x7\n00:00:07,000 --> 00:00:08,000\nq\n")
        (s / "defect_structure.srt").write_text(structure, encoding="utf-8", newline="\n")
        (s / "late.srt").write_bytes(srt([(5.5, 6.5, "x")]))
        (s / "late_ok.srt").write_bytes(srt([(5.5, 6.04, "x")]))
        (s / "stress_ru.srt").write_bytes(srt([(0, 2, "\u043c\u0430\u043c\u0430\u0301 \u043c\u044b\u043b\u0430 \u0440\u0430\u043c\u0443")]))
        plain_ru = clean_ru[3:].decode("utf-8").replace("\r\n", "\n")
        (s / "utf16.srt").write_bytes(plain_ru.encode("utf-16"))
        (s / "cp1251.srt").write_bytes(plain_ru.encode("cp1251"))
        (s / "bomb.srt").write_bytes(srt([(0, 2, "<" * 200000)]))
        (s / "empty.srt").write_bytes(b"")
        # review F-06: Arabic-Indic digits and a no-break space in a timing line are not readable by ffmpeg
        to_arabic = lambda text: "".join(chr(0x0660 + int(c)) if c.isdigit() else c for c in text)  # noqa: E731
        (s / "arabic_digits.srt").write_text("1\n" + to_arabic("00:00:00,000 --> 00:00:01,000") + "\nok\n", encoding="utf-8", newline="\n")
        (s / "nbsp_timing.srt").write_text("1\n00:00:00,000" + chr(0xA0) + "-->" + chr(0xA0) + "00:00:02,000\nok\n", encoding="utf-8", newline="\n")
        # review F-07: three cues without blank lines between them
        (s / "glued.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nfirst\n2\n00:00:01,500 --> 00:00:02,500\nsecond\n3\n00:00:03,000 --> 00:00:04,000\nthird\n",
                                     encoding="utf-8", newline="\n")
        (s / "huge.srt").write_bytes(b"1\n" * (4 * 1024 * 1024) + b"x")  # exactly 8 MiB + 1 byte
        (s / (NAME_RU + ".srt")).write_bytes(clean_ru)
        (s / (SRT_AR + ".srt")).write_bytes(srt([(0, 3, ARABIC_21)]))
        names = s / "names"  # same names as above but clean content, for the encoding scenarios
        names.mkdir(exist_ok=True)
        (names / (NAME_RU + ".srt")).write_bytes(clean_ru)
        (names / (SRT_AR + ".srt")).write_bytes(clean_ru)


# --------------------------------------------------------------------------- suite encoding

@scenario("encoding", "E00", "trap armed: ANSI code page 1251 and a plain child runs in cp1251", serial=True)
def e00(ctx: Ctx):
    try:
        import ctypes
        acp = ctypes.windll.kernel32.GetACP()
    except (ImportError, AttributeError, OSError) as exc:
        raise Fail(f"trap not armed: GetACP is unavailable ({type(exc).__name__}); this selftest certifies the owner's Windows machine") from None
    need(acp == 1251, f"trap not armed: the ANSI code page is {acp}, not 1251")
    code = "import locale,sys;print(locale.getpreferredencoding(False), sys.stdout.encoding, sys.flags.utf8_mode)"
    r = ctx.run(PLAIN + ["-c", code])
    got = r.out.decode("ascii", "replace").strip()
    need(r.rc == 0 and got == "cp1251 cp1251 0", f"trap not armed: a plain child prints {got!r} (stderr {r.err[-120:]!r}), expected 'cp1251 cp1251 0'")


@scenario("encoding", "E01", "red proof without kit code: the naive text=True probe crashes on the Cyrillic name")
def e01(ctx: Ctx):
    target = str(ctx.fx / (NAME_RU + ".mp4"))
    code = ("import subprocess,sys;"
            "r=subprocess.run(['ffprobe','-v','error','-show_entries','format=filename','-of','default=nw=1:nk=1',sys.argv[1]],capture_output=True,text=True);"
            "print(len(r.stdout))")
    red = ctx.run(PLAIN + ["-c", code, target])
    need(red.rc != 0, "trap not armed: the naive text=True probe survived the Cyrillic file name under cp1251")
    green = ctx.run([sys.executable, "-X", "utf8=1", "-c", code, target])
    need(green.rc == 0, f"the same probe also fails in UTF-8 mode, so the red result proves nothing: {green.err[-160:]!r}")


@scenario("encoding", "E02", "static audit: one subprocess call site, explicit encodings, no eval, bytecode off")
def e02(ctx: Ctx):
    problems: list[str] = []
    files = sorted(HERE.glob("*.py"))
    need(files, "no scripts found next to selftest.py")
    runners = {"run", "Popen", "check_output", "check_call", "call"}
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        sites = 0
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                if "subprocess" in names and path.name in CLI_NAMES:
                    problems.append(f"{path.name}:{node.lineno} imports subprocess (only _qa_common may)")
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            keywords = {k.arg: k.value for k in node.keywords if k.arg}
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "subprocess" and func.attr in runners:
                sites += 1
                if path.name == "_qa_common.py":
                    for key, want in (("encoding", "utf-8"), ("errors", "replace")):
                        value = keywords.get(key)
                        if not (isinstance(value, ast.Constant) and value.value == want):
                            problems.append(f"{path.name}:{node.lineno} subprocess call lacks {key}={want!r}")
                    shell = keywords.get("shell")
                    if shell is not None and not (isinstance(shell, ast.Constant) and shell.value is False):
                        problems.append(f"{path.name}:{node.lineno} subprocess call uses shell")
                elif path.name != "selftest.py":
                    problems.append(f"{path.name}:{node.lineno} calls subprocess directly")
            if isinstance(func, ast.Name) and func.id in ("eval", "exec"):
                problems.append(f"{path.name}:{node.lineno} uses {func.id}")
            is_open = (isinstance(func, ast.Name) and func.id == "open") or (isinstance(func, ast.Attribute) and func.attr == "open")
            if is_open:
                position = 1 if isinstance(func, ast.Name) else 0
                mode = node.args[position] if len(node.args) > position else keywords.get("mode")
                binary = isinstance(mode, ast.Constant) and isinstance(mode.value, str) and "b" in mode.value
                if not binary and "encoding" not in keywords:
                    problems.append(f"{path.name}:{node.lineno} text-mode open() without encoding=")
            if isinstance(func, ast.Attribute) and func.attr in ("read_text", "write_text") and "encoding" not in keywords:
                problems.append(f"{path.name}:{node.lineno} {func.attr}() without encoding=")
        if path.name == "_qa_common.py" and sites != 1:
            problems.append(f"_qa_common.py has {sites} subprocess call sites, expected exactly 1")
        if path.name in CLI_NAMES:
            body = tree.body
            flag = next((i for i, n in enumerate(body) if isinstance(n, ast.Assign) and any(
                isinstance(t, ast.Attribute) and t.attr == "dont_write_bytecode" for t in n.targets)), None)
            imp = next((i for i, n in enumerate(body) if isinstance(n, ast.Import) and any(a.name == "_qa_common" for a in n.names)), None)
            if flag is None or imp is None or flag > imp:
                problems.append(f"{path.name} does not set sys.dont_write_bytecode before import _qa_common")
    need(not problems, "; ".join(problems[:5]) + (f" (+{len(problems) - 5} more)" if len(problems) > 5 else ""))


@scenario("encoding", "E03", "--help of every script is instant, ASCII and creates nothing")
def e03(ctx: Ctx):
    empty = ctx.new_dir("e03_cwd")
    limit = ctx.instant_limit(3.0)
    for script in CLI_NAMES + ("selftest.py",):
        for _attempt in range(3):  # a slow answer is retried: a loaded machine is not a slow script, a heavy import is slow every time
            r = ctx.run(PLAIN + [str(HERE / script), "--help"], cwd=empty, timeout=60)
            if r.rc != 0 or r.seconds < limit:
                break
        need(r.rc == 0, f"{script} --help exits {r.rc}")
        need(r.out.isascii(), f"{script} --help is not ASCII")
        need(r.seconds < limit, f"{script} --help took {r.seconds:.1f} s on each of 3 attempts (limit {limit:.1f} s)")
        text = r.out.decode("ascii")
        need("Traceback" not in text and b"Traceback" not in r.err, f"{script} --help shows a Traceback")
        need(len(text.splitlines()) <= 70, f"{script} --help has {len(text.splitlines())} lines (max 70)")
        if script != "selftest.py":
            need("qa-delivery.md" in text, f"{script} --help does not point to qa-delivery.md")
        need(not list(empty.iterdir()), f"{script} --help created files in the working folder")


@scenario("encoding", "E04", "every gate x Cyrillic/Arabic names x plain cp1251/isolated: exit 0 and strict UTF-8 JSON")
def e04(ctx: Ctx):
    def one(mode: str, name: str, script: str, args: list, ext: str):
        r = ctx.go(script, args, 0, mode=mode)
        need(r.d["file"].endswith(name + ext), f"{script} {mode}: file {r.d['file']!r} does not end with the name")
        return True

    jobs = []
    for mode in ("plain", "iso"):
        for name in (NAME_RU, NAME_AR):
            media = str(ctx.fx / (name + ".mp4"))
            jobs.append(lambda m=mode, n=name, p=media: one(m, n, "validate_render.py", [p], ".mp4"))
            jobs.append(lambda m=mode, n=name, p=media: one(m, n, "audio_loudness_report.py", [p, "--target-lufs", "-23", "--lufs-tolerance", "0.5"], ".mp4"))
        for name in (NAME_RU, SRT_AR):
            jobs.append(lambda m=mode, n=name: one(m, n, "check_subtitles.py", [str(ctx.srt / "names" / (n + ".srt"))], ".srt"))
    ctx.parallel(jobs)


@scenario("encoding", "E05", "a network (UNC) path is refused before any filesystem call")
def e05(ctx: Ctx):
    limit = ctx.instant_limit(3.0)
    for _attempt in range(3):  # retried on a loaded machine; a real network lookup would be slow every time
        r = ctx.go("validate_render.py", ["\\\\127.0.0.1\\x\\y.mp4"], 3)
        if r.seconds < limit:
            break
    need(r.seconds < limit, f"UNC refusal took {r.seconds:.1f} s on each of 3 attempts (limit {limit:.1f} s)")


@scenario("encoding", "E06", "a file name starting with a dash works after --")
def e06(ctx: Ctx):
    ctx.go("validate_render.py", ["--", "-x.mp4"], 0, cwd=ctx.fx)


@scenario("encoding", "E08", "a planted ffprobe.exe in the working folder is never launched")
def e08(ctx: Ctx):
    if os.name != "nt":
        raise Skip("the current-directory search order is a Windows behaviour")
    planted = ctx.new_dir("e08_planted")
    (planted / "ffprobe.exe").write_bytes(b"")   # not a valid program: launching it fails at once, so a bare-name lookup shows
    # The owner's machine sets NoDefaultCurrentDirectoryInExePath, a stock Windows does not. os.environ upper-cases
    # names on Windows, so the variable has to be dropped case-insensitively or this scenario could never fail.
    env = {k: v for k, v in ctx.env.items() if k.upper() != "NODEFAULTCURRENTDIRECTORYINEXEPATH"}
    ctx.go(VR, [fx(ctx, "A.mp4")], 0, cwd=planted, env=env)


@scenario("encoding", "E09", "launched without -B and without PYTHONDONTWRITEBYTECODE the gates leave no __pycache__")
def e09(ctx: Ctx):
    # Runs a COPY of the scripts: if the guard is ever lost, the real skill folder is not polluted by this very test.
    qa_dir = ctx.mini_tree("e09") / "video-editor" / "scripts" / "delivery_qa"
    env = {k: v for k, v in ctx.env.items() if k != "PYTHONDONTWRITEBYTECODE"}
    for script in CLI_NAMES:
        r = ctx.run([sys.executable, "-X", "utf8=0", str(qa_dir / script), "--help"], env=env, timeout=30)  # no -B on purpose
        need(r.rc == 0, f"{script} --help exits {r.rc}")
    need(not (qa_dir / "__pycache__").exists(),
         "a gate wrote __pycache__ next to itself: sys.dont_write_bytecode must be set before 'import _qa_common'")


def static_listing_problems() -> list[str]:
    problems = []
    scripts = {p.name for p in HERE.iterdir()}
    for name in sorted(scripts - EXPECTED_SCRIPTS):
        problems.append(f"unexpected entry in delivery_qa/: {name}")
    for name in sorted(EXPECTED_SCRIPTS - scripts):
        problems.append(f"missing script: {name}")
    if TEMPLATES.is_dir():
        templates = {p.name for p in TEMPLATES.iterdir()}
        for name in sorted(templates - REQUIRED_TEMPLATES - OPTIONAL_TEMPLATES):
            problems.append(f"unexpected entry in templates/delivery_qa/: {name}")
        for name in sorted(REQUIRED_TEMPLATES - templates):
            problems.append(f"missing profile file: {name}")
    else:
        problems.append("templates/delivery_qa/ is missing")
    return problems


@scenario("encoding", "E07", "fixtures untouched, folders hold exactly the expected files, no debris", last=True)
def e07(ctx: Ctx):
    problems = static_listing_problems()
    for name, (digest, mtime) in ctx.fixture_state.items():
        path = ctx.fx / name
        if not path.is_file():
            problems.append(f"fixture {name} disappeared")
        elif sha256(path) != digest or path.stat().st_mtime_ns != mtime:
            problems.append(f"fixture {name} was modified by a gate")
    leftovers = [p.name for p in ctx.base.rglob("*.tmp-*")]
    if leftovers:
        problems.append(f"temporary report files left behind: {leftovers[:3]}")
    need(not problems, "; ".join(problems[:4]))


# --------------------------------------------------------------------------- suite parity

def read_template(name: str) -> dict:
    return json.loads((TEMPLATES / name).read_text(encoding="utf-8"))


def dig(obj, dotted: str):
    for part in dotted.split("."):
        obj = obj[part]
    return obj


def check_parity(ctx: Ctx, set_name: str, only: str | None = None) -> None:
    data = read_template(set_name)
    mismatches, skipped, checked = [], [], 0
    for pname, profile in data["profiles"].items():
        if only and pname != only:
            continue
        for entry in profile.get("parity", []):
            source = SKILLS / entry["file"]
            if not source.is_file():
                skipped.append(entry["file"])
                continue
            text = source.read_text(encoding="utf-8", errors="replace")
            hits = list(re.finditer(entry["regex"], text))
            if len(hits) != 1:
                mismatches.append(f"{pname}: {entry['file']} pattern matched {len(hits)} times, expected exactly once")
                continue
            groups, index = hits[0].groups(), 0
            for path, factor in entry.get("map", []):
                got, want = float(groups[index]) * factor, dig(profile, path)
                index += 1
                if round(got, 9) != round(float(want), 9):
                    mismatches.append(f"{pname}: {path} is {want} but {entry['file']} says {got}")
            for (path,) in entry.get("map_text", []):
                got, want = groups[index], dig(profile, path)
                index += 1
                if got != want:
                    mismatches.append(f"{pname}: {path} is {want!r} but {entry['file']} says {got!r}")
            line = text.count("\n", 0, hits[0].start()) + 1
            if line != entry.get("line"):
                ctx.notes.append(f"parity: {pname} {entry['file']} moved from line {entry.get('line')} to {line}")
            checked += 1
    need(not mismatches, "; ".join(mismatches[:4]))
    if not checked:
        raise Skip("parity source files absent: " + ", ".join(sorted(set(skipped))[:3]))


@scenario("parity", "P01", "loudness profile numbers equal the gates in our own code (file:line parity)")
def p01(ctx: Ctx):
    check_parity(ctx, "loudness-profiles.json")


@scenario("parity", "P02", "story-v3-house render profile equals final_check.py")
def p02(ctx: Ctx):
    check_parity(ctx, "render-profiles.json", only="story-v3-house")


@scenario("parity", "P03", "shipped profile files: schema, kinds, sources, dates, shapes")
def p03(ctx: Ctx):
    latest = datetime.date.today() + datetime.timedelta(days=1)  # tolerance for a profile dated on a UTC-ahead day
    for name, kind in (("loudness-profiles.json", "loudness"), ("render-profiles.json", "render"), ("subtitle-profiles.json", "subtitle")):
        data = read_template(name)
        need(data.get("schema") == "delivery-qa-profiles/1" and data.get("kind") == kind, f"{name}: wrong schema or kind")
        for pname, profile in data["profiles"].items():
            for key in ("description", "spec_kind", "spec_source", "checked_at", "values"):
                need(key in profile, f"{name}/{pname}: missing {key}")
            need(profile["spec_kind"] in ("house", "published", "template"), f"{name}/{pname}: bad spec_kind")
            if profile["spec_kind"] == "house":
                try:
                    when = datetime.date.fromisoformat(profile["checked_at"])
                except ValueError:
                    raise Fail(f"{name}/{pname}: checked_at is not a date") from None
                need(when <= latest, f"{name}/{pname}: checked_at is in the future")
                need(profile["spec_source"].strip(), f"{name}/{pname}: house profile without spec_source")
            if kind == "loudness":
                for number in list(profile["values"].values()) + list(profile.get("tolerance", {}).values()):
                    need(number is None or (isinstance(number, (int, float)) and not isinstance(number, bool)), f"{name}/{pname}: a number is not a number")
                need(set(profile.get("enforce", [])) <= {"integrated_lufs", "true_peak", "loudness_range"}, f"{name}/{pname}: unknown gate in enforce")


@scenario("parity", "P04", "subtitle profiles ship empty on purpose")
def p04(ctx: Ctx):
    data = read_template("subtitle-profiles.json")
    for pname, profile in data["profiles"].items():
        need(all(v is None for v in profile["values"].values()), f"{pname}: a threshold is filled in")
        need(profile["spec_source"] == "" and profile["checked_at"] == "" and profile["spec_kind"] == "template", f"{pname}: not an empty template")


# --------------------------------------------------------------------------- suite render

VR = "validate_render.py"


def fx(ctx: Ctx, name: str) -> str:
    return str(ctx.fx / name)


@scenario("render", "R01", "plain 720p file: pass, display geometry, cfr, decode not run")
def r01(ctx: Ctx):
    r = ctx.go(VR, [fx(ctx, "A.mp4")], 0)
    stream = r.d["media"]["video"][0]
    need(stream["width"] == 1280 and stream["frame_rate_mode"] == "cfr", f"unexpected stream {stream}")
    need(r.d["checks"]["decode"] is None and "decode_not_run" in codes(r.d["notes"]), "decode should be reported as not run")


@scenario("render", "R02", "decode requested and clean")
def r02(ctx: Ctx):
    r = ctx.go(VR, [fx(ctx, "A.mp4"), "--decode"], 0)
    need(r.d["checks"]["decode"] is True, "checks.decode is not true")


@scenario("render", "R03", "matching profile with strict completeness passes")
def r03(ctx: Ctx):
    r = ctx.go(VR, [fx(ctx, "A.mp4"), "--profile", ctx.prof / "sel-render.json", "--profile-name", "sel-A-match", "--strict-profile", "--decode"], 0)
    need(r.d["profile"]["complete"] is True, "profile.complete is not true")


@scenario("render", "R04", "wrong size is named field by field")
def r04(ctx: Ctx):
    r = ctx.go(VR, [fx(ctx, "A.mp4"), "--profile", ctx.prof / "sel-render.json", "--profile-name", "sel-A-wrong-size", "--strict-profile"], 1)
    by_field = {e["field"]: e for e in r.d["errors"] if e["code"] == "profile_mismatch"}
    need(by_field.get("video_stream[1].width", {}).get("expected") == 1920 and by_field["video_stream[1].width"]["actual"] == 1280, f"width mismatch missing: {by_field}")
    need("video_stream[1].height" in by_field, "height mismatch missing")


@scenario("render", "R05", "rotation: display orientation, not coded size")
def r05(ctx: Ctx):
    r = ctx.go(VR, [fx(ctx, "R.mp4"), "--aspect", "portrait"], 0)
    stream = r.d["media"]["video"][0]
    need((stream["rotation_deg"], stream["display_width"], stream["display_height"], stream["orientation"]) == (90, 720, 1280, "portrait"), f"rotation fields {stream}")
    need("rotation_applied" in codes(r.d["notes"]), "note rotation_applied missing")
    need("aspect_mismatch" in codes(ctx.go(VR, [fx(ctx, "R.mp4"), "--aspect", "landscape"], 1).d["errors"]), "landscape on a rotated file should fail")
    ctx.go(VR, [fx(ctx, "A.mp4"), "--aspect", "landscape"], 0)
    ctx.go(VR, [fx(ctx, "A.mp4"), "--aspect", "portrait"], 1)


@scenario("render", "R06", "truncated file: probe passes, only --decode catches it")
def r06(ctx: Ctx):
    need("decode_failed" in codes(ctx.go(VR, [fx(ctx, "broken.mp4"), "--decode"], 1).d["errors"]), "decode_failed missing")
    r = ctx.go(VR, [fx(ctx, "broken.mp4")], 0)
    need("decode_not_run" in codes(r.d["notes"]), "the undecoded verdict should say decode was not run")


@scenario("render", "R07", "a text file is a verdict, not a crash")
def r07(ctx: Ctx):
    r = ctx.go(VR, [fx(ctx, "notmedia.mp4")], 1)
    need("probe_failed" in codes(r.d["errors"]) and r.d["media"] is None, "probe_failed with media null expected")


@scenario("render", "R08", "audio policy")
def r08(ctx: Ctx):
    need("audio_required_missing" in codes(ctx.go(VR, [fx(ctx, "B.mp4"), "--audio", "required"], 1).d["errors"]), "audio_required_missing missing")
    ctx.go(VR, [fx(ctx, "B.mp4"), "--audio", "forbidden"], 0)
    need(ctx.go(VR, [fx(ctx, "B.mp4")], 0).d["media"]["audio_stream_count"] == 0, "audio_stream_count should be 0")
    need("audio_forbidden_present" in codes(ctx.go(VR, [fx(ctx, "A.mp4"), "--audio", "forbidden"], 1).d["errors"]), "audio_forbidden_present missing")
    # a digitally silent track IS an audio stream: the policy passes it, and audio_loudness_report (L08) is the gate that rejects it
    ctx.go(VR, [fx(ctx, "silent.mp4"), "--audio", "required"], 0)


@scenario("render", "R09", "SAR and VFR need a human")
def r09(ctx: Ctx):
    r = ctx.go(VR, [fx(ctx, "sar.mp4")], 2)
    need("sar_not_square" in codes(r.d["review"]) and not r.d["errors"], "sar_not_square review expected")
    r = ctx.go(VR, [fx(ctx, "vfr.mp4")], 2)
    need("vfr_suspected" in codes(r.d["review"]) and r.d["media"]["video"][0]["frame_rate"] == "2310/181", f"vfr fields {r.d['media']['video'][0]}")


@scenario("render", "R10", "audio/video length difference")
def r10(ctx: Ctx):
    r = ctx.go(VR, [fx(ctx, "avd.mp4"), "--max-av-delta", "0.1"], 2)
    entry = next((e for e in r.d["review"] if e["code"] == "av_duration_delta"), None)
    need(entry is not None and 1.95 <= entry["value"] <= 2.05, f"av_duration_delta entry {entry}")
    r = ctx.go(VR, [fx(ctx, "avd.mp4")], 0)
    near(r.d["media"]["av_duration_delta_seconds"], 2.0, 0.05, "av_duration_delta_seconds")


@scenario("render", "R18", "a constant-rate file is judged by its nominal rate; decimals match NTSC, 30 against 29.97 still differs (review F-02, F-03)")
def r18(ctx: Ctx):
    profiles = ctx.prof / "sel-render.json"
    r = ctx.go(VR, [fx(ctx, "ms30.mp4"), "--profile", profiles, "--profile-name", "sel-portrait-30", "--strict-profile"], 0)
    stream = r.d["media"]["video"][0]
    need(stream["frame_rate_mode"] == "cfr" and stream["r_frame_rate"] == "30/1", f"fixture is not the intended constant-rate 30 fps stream: {stream}")
    ctx.go(VR, [fx(ctx, "ntsc.mp4"), "--profile", profiles, "--profile-name", "sel-ntsc-decimal", "--strict-profile"], 0)
    r = ctx.go(VR, [fx(ctx, "ntsc.mp4"), "--profile", profiles, "--profile-name", "sel-ntsc-wrong"], 1)
    need(any(e["code"] == "profile_mismatch" and e["field"] == "video_stream[1].frame_rate" for e in r.d["errors"]), "30 against 29.97 must stay a mismatch")


@scenario("render", "R19", "a requested audio/video length check that cannot be evaluated is never a pass (review F-01)")
def r19(ctx: Ctx):
    r = ctx.go(VR, [fx(ctx, "avd.mkv"), "--max-av-delta", "0.1"], 2)
    need("av_duration_delta_unverifiable" in codes(r.d["review"]) and not r.d["errors"], f"review entries {codes(r.d['review'])}")
    r = ctx.go(VR, [fx(ctx, "avd.mkv")], 0)
    need("av_delta_unknown" in codes(r.d["notes"]), "note av_delta_unknown expected when no limit is given")


@scenario("render", "R11", "duration bounds")
def r11(ctx: Ctx):
    need("duration_below_min" in codes(ctx.go(VR, [fx(ctx, "A.mp4"), "--min-duration", "7"], 1).d["errors"]), "duration_below_min missing")
    need("duration_above_max" in codes(ctx.go(VR, [fx(ctx, "A.mp4"), "--max-duration", "5"], 1).d["errors"]), "duration_above_max missing")
    ctx.go(VR, [fx(ctx, "A.mp4"), "--min-duration", "7", "--max-duration", "5"], 3)


@scenario("render", "R12", "an empty profile fails only in strict mode")
def r12(ctx: Ctx):
    args = [fx(ctx, "A.mp4"), "--profile", ctx.prof / "sel-render.json", "--profile-name", "sel-empty"]
    r = ctx.go(VR, args + ["--strict-profile"], 1)
    entry = next((e for e in r.d["errors"] if e["code"] == "strict_profile_incomplete"), None)
    need(entry is not None and entry["missing"], f"strict_profile_incomplete with missing[] expected, got {r.d['errors']}")
    ctx.go(VR, args, 0)


@scenario("render", "R13", "usage and input errors are exit 3")
def r13(ctx: Ctx):
    sel = ctx.prof / "sel-render.json"
    a = fx(ctx, "A.mp4")
    ctx.go(VR, [a, "--strict-profile"], 3)
    ctx.go(VR, [a, "--profile", sel], 3)
    unknown = ctx.go(VR, [a, "--profile", sel, "--profile-name", "nope"], 3)
    need("sel-A-match" in unknown.text("err"), "the unknown-name message should list the available names")
    ctx.go(VR, [a, "--profile", ctx.prof / "sel-loud.json", "--profile-name", "sel-oracle-pass"], 3)
    ctx.go(VR, [str(ctx.fx / "does-not-exist.mp4")], 3)
    ctx.go(VR, [str(ctx.fx)], 3)
    ctx.go(VR, [a, "--aspect", "square"], 3)


@scenario("render", "R14", "hostile profile numbers are refused fast")
def r14(ctx: Ctx):
    limit = ctx.instant_limit(2.0)
    for name in ("fr-exponent", "fr-zero", "width-string", "width-bool"):
        for _attempt in range(3):  # retried on a loaded machine; Fraction('1e10000000') costs 18 s every time
            r = ctx.go(VR, [fx(ctx, "A.mp4"), "--profile", ctx.prof / "sel-hostile.json", "--profile-name", name], 3)
            if r.seconds < limit:
                break
        need(r.seconds < limit, f"{name}: refusal took {r.seconds:.1f} s on each of 3 attempts (limit {limit:.1f} s)")


def report_file_checks(ctx: Ctx, script: str, args: list, folder: Path, source_name: str, input_path: Path) -> None:
    target = folder / "r.json"
    r = ctx.go(script, args + ["--report", target], 0)
    written = json.loads(target.read_text(encoding="utf-8"), parse_constant=refuse_json_constant)
    stdout = dict(r.d)
    written.pop("generated_at", None)
    stdout.pop("generated_at", None)
    need(written == stdout, "the report file differs from stdout")
    ctx.go(script, args + ["--report", target], 3)
    ctx.go(script, args + ["--report", target, "--force"], 0)
    before = sha256(input_path)
    ctx.go(script, args + ["--report", input_path], 3)
    need(sha256(input_path) == before, f"{source_name} was overwritten by --report")
    guarded = Path.home() / ".claude" / "delivery_qa_selftest_must_not_exist.json"
    ctx.go(script, args + ["--report", guarded], 3)
    need(not guarded.exists(), "a report was written under ~/.claude")
    need(not list(folder.glob("*.tmp-*")), "a temporary report file was left behind")


@scenario("render", "R15", "--report: atomic, equal to stdout, never silent")
def r15(ctx: Ctx):
    report_file_checks(ctx, VR, [fx(ctx, "A.mp4")], ctx.new_dir("R15"), "A.mp4", ctx.fx / "A.mp4")


@scenario("render", "R16", "two audio tracks are counted")
def r16(ctx: Ctx):
    need(ctx.go(VR, [fx(ctx, "two_audio.mp4")], 0).d["media"]["audio_stream_count"] == 2, "audio_stream_count should be 2")


@scenario("render", "R17", "stdout is one JSON document, stderr one summary line")
def r17(ctx: Ctx):
    r = ctx.cli(VR, [fx(ctx, "A.mp4")])
    r.json()
    lines = r.text("err").splitlines()
    need(len(lines) == 1 and lines[0].startswith("VALIDATE_RENDER: PASS"), f"stderr {lines!r}")


# --------------------------------------------------------------------------- suite loudness

ALR = "audio_loudness_report.py"
PROFILES_ALL = "loudness-profiles.json"


def wav(ctx: Ctx, name: str) -> str:
    return str(ctx.fx / name)


@scenario("loudness", "L00", "oracle self-check: raw ffmpeg reads the sine files as the analytic values", serial=True)
def l00(ctx: Ctx):
    for name, level in (("L-23", -23.0), ("L-14", -14.0), ("L-16", -16.0), ("HOT", -0.5)):
        argv = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-i", wav(ctx, name + ".wav"), "-vn", "-af",
                "ebur128=peak=true:framelog=quiet", "-f", "null", "-"]
        r = ctx.run(argv)
        tail = r.err.decode("utf-8", "replace")
        tail = tail[tail.rfind("Summary:"):]
        loud = re.search(r"^\s*I:\s+(-?\d+(?:\.\d+)?)\s+LUFS", tail, re.M)
        rng = re.search(r"^\s*LRA:\s+(-?\d+(?:\.\d+)?)\s+LU", tail, re.M)
        peak = re.search(r"^\s*Peak:\s+(-?\d+(?:\.\d+)?)\s+dBFS", tail, re.M)
        if not (loud and rng and peak and abs(float(loud.group(1)) - level) <= 0.1 and abs(float(peak.group(1)) - level) <= 0.1
                and float(rng.group(1)) <= 0.1):
            ctx.oracle_ok = False
            raise Fail(f"oracle fixture broken: {name}.wav reads I={loud and loud.group(1)} TP={peak and peak.group(1)} LRA={rng and rng.group(1)}, expected {level}")


@scenario("loudness", "L01", "profile mode against the oracle: values, deviation, headroom")
def l01(ctx: Ctx):
    r = ctx.go(ALR, [wav(ctx, "L-23.wav"), "--profile", ctx.prof / "sel-loud.json", "--profile-name", "sel-oracle-pass"], 0)
    m, dev = r.d["measured"], r.d["deviation"]
    near(m["integrated_lufs"], -23.0, 0.1, "integrated")
    near(m["true_peak_dbtp"], -23.0, 0.1, "true peak")
    need(m["loudness_range_lu"] is not None and m["loudness_range_lu"] <= 0.1, f"LRA {m['loudness_range_lu']}")
    near(dev["integrated_lu"], 0.0, 0.1, "deviation")
    near(dev["true_peak_margin_db"], 22.0, 0.1, "margin")


@scenario("loudness", "L02", "explicit gates can reach pass (the kit never could)")
def l02(ctx: Ctx):
    for name, level in (("L-14", -14), ("L-16", -16), ("L-23", -23)):
        r = ctx.go(ALR, [wav(ctx, name + ".wav"), "--target-lufs", str(level), "--lufs-tolerance", "0.1", "--true-peak-dbtp", "-1.0", "--max-lra", "1"], 0)
        need(r.d["mode"] == "explicit" and r.d["profile"] is None, f"{name}: mode {r.d['mode']} profile {r.d['profile']}")


@scenario("loudness", "L03", "wrong integrated loudness fails with the deviation")
def l03(ctx: Ctx):
    r = ctx.go(ALR, [wav(ctx, "L-23.wav"), "--target-lufs", "-14", "--lufs-tolerance", "1"], 1)
    need("integrated_out_of_range" in codes(r.d["errors"]), "integrated_out_of_range missing")
    near(r.d["deviation"]["integrated_lu"], -9.0, 0.1, "deviation")


@scenario("loudness", "L04", "true peak above the ceiling fails")
def l04(ctx: Ctx):
    r = ctx.go(ALR, [wav(ctx, "HOT.wav"), "--target-lufs", "-0.5", "--lufs-tolerance", "1", "--true-peak-dbtp", "-1.5"], 1)
    need(codes(r.d["errors"]) == ["true_peak_above_ceiling"], f"errors {codes(r.d['errors'])}")


@scenario("loudness", "L05", "reel-house has no tolerance: needs_review, never a silent pass")
def l05(ctx: Ctx):
    r = ctx.go(ALR, [wav(ctx, "L-14.wav"), "--profile", TEMPLATES / PROFILES_ALL, "--profile-name", "reel-house"], 2)
    need("integrated_tolerance_missing" in codes(r.d["review"]) and not r.d["errors"], f"review {codes(r.d['review'])}")
    need(r.d["checks"]["integrated_lufs"] is None and r.d["targets"]["enforced"] == ["integrated_lufs"], f"checks {r.d['checks']} targets {r.d['targets']}")


@scenario("loudness", "L06", "shipped webinar and story-v3 profiles grade as their own gates do")
def l06(ctx: Ctx):
    shipped = TEMPLATES / PROFILES_ALL
    ctx.go(ALR, [wav(ctx, "L-16.wav"), "--profile", shipped, "--profile-name", "webinar-house"], 0)
    r = ctx.go(ALR, [wav(ctx, "L-23.wav"), "--profile", shipped, "--profile-name", "webinar-house"], 1)
    near(r.d["deviation"]["integrated_lu"], -7.0, 0.1, "webinar deviation")
    ctx.go(ALR, [wav(ctx, "L-16.wav"), "--profile", shipped, "--profile-name", "story-v3-house"], 0)
    r = ctx.go(ALR, [wav(ctx, "HOT.wav"), "--profile", shipped, "--profile-name", "story-v3-house"], 1)
    need({"integrated_out_of_range", "true_peak_above_ceiling"} <= set(codes(r.d["errors"])), f"errors {codes(r.d['errors'])}")


@scenario("loudness", "L07", "an advisory ceiling is a note, not a verdict")
def l07(ctx: Ctx):
    r = ctx.go(ALR, [wav(ctx, "L-23.wav"), "--profile", ctx.prof / "sel-loud.json", "--profile-name", "sel-adv"], 0)
    need("advisory_true_peak_above_ceiling" in codes(r.d["notes"]), f"notes {codes(r.d['notes'])}")


@scenario("loudness", "L08", "digital silence is not measurable and JSON stays finite")
def l08(ctx: Ctx):
    r = ctx.go(ALR, [fx(ctx, "silent.mp4"), "--target-lufs", "-23", "--lufs-tolerance", "1"], 1)
    need("not_measurable" in codes(r.d["errors"]) and r.d["measured"]["true_peak_dbtp"] is None, f"report {r.d['errors']} {r.d['measured']}")


@scenario("loudness", "L09", "no audio stream and too-short audio are verdicts")
def l09(ctx: Ctx):
    r = ctx.go(ALR, [fx(ctx, "B.mp4"), "--target-lufs", "-23", "--lufs-tolerance", "1"], 1)
    need("no_audio_stream" in codes(r.d["errors"]) and r.d["checks"]["audio_stream"] is False, f"report {r.d['errors']} {r.d['checks']}")
    r = ctx.go(ALR, [wav(ctx, "SHORT.wav"), "--target-lufs", "-23", "--lufs-tolerance", "1"], 1)
    need("not_measurable" in codes(r.d["errors"]), "SHORT.wav should be not_measurable")


@scenario("loudness", "L10", "stream selection among several audio tracks")
def l10(ctx: Ctx):
    two = fx(ctx, "two_audio.mp4")
    r = ctx.go(ALR, [two, "--stream", "1", "--target-lufs", "-23", "--lufs-tolerance", "0.3"], 0)
    need(r.d["audio_streams_total"] == 2 and "stream_selected" in codes(r.d["notes"]), f"total {r.d['audio_streams_total']} notes {codes(r.d['notes'])}")
    r = ctx.go(ALR, [two, "--stream", "0", "--target-lufs", "-23", "--lufs-tolerance", "0.3"], 1)
    near(r.d["measured"]["integrated_lufs"], -21.8, 0.3, "stream 0 loudness")
    out_of_range = ctx.go(ALR, [two, "--stream", "2", "--target-lufs", "-23", "--lufs-tolerance", "0.3"], 3)
    need("2 audio streams" in out_of_range.text("err"), f"stderr {out_of_range.text('err')!r}")


@scenario("loudness", "L17", "audio parameters that change inside the stream are refused, never graded on the last part only (review F-04)")
def l17(ctx: Ctx):
    r = ctx.go(ALR, [fx(ctx, "mixed.aac"), "--target-lufs", "-16", "--lufs-tolerance", "1"], 3)
    need("several ebur128 Summary" in r.text("err"), f"stderr {r.text('err')!r}")


@scenario("loudness", "L11", "AAC keeps integrated loudness")
def l11(ctx: Ctx):
    ctx.go(ALR, [fx(ctx, "A.mp4"), "--target-lufs", "-23", "--lufs-tolerance", "0.3"], 0)


@scenario("loudness", "L12", "usage and hostile inputs are exit 3")
def l12(ctx: Ctx):
    f, sel = wav(ctx, "L-23.wav"), ctx.prof / "sel-loud.json"
    cases = [
        [f, "--profile", sel, "--profile-name", "sel-oracle-pass", "--target-lufs", "-23"],
        [f],
        [f, "--lufs-tolerance", "0.3"],
        [f, "--true-peak-dbtp", "0"],
        [f, "--target-lufs", "nan", "--lufs-tolerance", "1"],
        [f, "--target-lufs", "1e3", "--lufs-tolerance", "1"],
        [f, "--target-lufs", "-14,5", "--lufs-tolerance", "1"],
        [f, "--target-lufs", "-23", "--lufs-tolerance", "1", "--stream", "-1"],
        [f, "--profile", sel, "--profile-name", "nope"],
        [f, "--profile", sel, "--profile-name", "sel-bad-tol-string"],
        [f, "--profile", TEMPLATES / "render-profiles.json", "--profile-name", "template"],
    ]
    for args in cases:
        ctx.go(ALR, args, 3)


@scenario("loudness", "L13", "undocumented or empty profiles need a human")
def l13(ctx: Ctx):
    sel = ctx.prof / "sel-loud.json"
    r = ctx.go(ALR, [wav(ctx, "L-23.wav"), "--profile", sel, "--profile-name", "sel-no-meta"], 2)
    need("profile_metadata_incomplete" in codes(r.d["review"]), f"review {codes(r.d['review'])}")
    r = ctx.go(ALR, [wav(ctx, "L-23.wav"), "--profile", sel, "--profile-name", "sel-no-enforce"], 2)
    need("no_enforced_gates" in codes(r.d["review"]), f"review {codes(r.d['review'])}")


@scenario("loudness", "L14", "no hard-coded assurances in the report")
def l14(ctx: Ctx):
    r = ctx.go(ALR, [wav(ctx, "L-23.wav"), "--target-lufs", "-23", "--lufs-tolerance", "0.3"], 0)
    need("source_modified" not in r.d and "projected_after_normalization" not in r.d, "a constant assurance key is present")


@scenario("loudness", "L15", "float noise at the tolerance edge does not fail a legitimate file")
def l15(ctx: Ctx):
    ctx.go(ALR, [wav(ctx, "L-16.3.wav"), "--profile", TEMPLATES / PROFILES_ALL, "--profile-name", "webinar-house"], 0)


@scenario("loudness", "L16", "in-process check(): prints nothing, does not exit, returns the verdict", serial=True)
def l16(ctx: Ctx):
    import contextlib
    import io
    sys.dont_write_bytecode = True  # before the import, or the module writes its own .pyc into the skill folder
    sys.path.insert(0, str(HERE))
    try:
        import audio_loudness_report as alr
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                report = alr.check(wav(ctx, "L-23.wav"), target_lufs=-23, lufs_tolerance=0.3)
            except SystemExit:
                raise Fail("check() called sys.exit") from None
    finally:
        sys.path.remove(str(HERE))
    need(report["verdict"] == "pass" and report["exit_code"] == 0, f"verdict {report.get('verdict')}")
    need(out.getvalue() == "" and err.getvalue() == "", "check() printed something")


# --------------------------------------------------------------------------- suite subtitles

CS = "check_subtitles.py"


def srt(ctx: Ctx, name: str) -> str:
    return str(ctx.srt / name)


@scenario("subtitles", "S01", "clean Russian SRT: pass, encoding facts, honest coverage")
def s01(ctx: Ctx):
    r = ctx.go(CS, [srt(ctx, "clean_ru.srt")], 0)
    need(r.d["cue_count"] == 3 and r.d["encoding"] == {"decoded_as": "utf-8", "bom": True, "line_endings": "crlf"}, f"{r.d['cue_count']} {r.d['encoding']}")
    near(r.d["stats"]["max_cps"], 12.0, 0.01, "max_cps")
    need(r.d["stats"]["max_line_chars"] == 24 and r.d["coverage"]["thresholds_applied"] == [], f"stats {r.d['stats']} coverage {r.d['coverage']}")
    need("thresholds_not_applied" in codes(r.d["notes"]), "thresholds_not_applied note missing")


@scenario("subtitles", "S02", "Arabic with harakat and a bidi mark counts base letters only")
def s02(ctx: Ctx):
    r = ctx.go(CS, [srt(ctx, "clean_ar.srt")], 0)
    near(r.d["stats"]["max_cps"], 4.5, 0.01, "max_cps")
    need(r.d["stats"]["max_line_chars"] == 9, f"max_line_chars {r.d['stats']['max_line_chars']}")


@scenario("subtitles", "S03", "NFD and NFC French give identical numbers")
def s03(ctx: Ctx):
    nfc = ctx.go(CS, [srt(ctx, "fr_nfc.srt")], 0).d
    nfd = ctx.go(CS, [srt(ctx, "fr_nfd.srt")], 0).d
    need(nfc["stats"] == nfd["stats"], f"stats differ: {nfc['stats']} vs {nfd['stats']}")
    near(nfc["stats"]["max_cps"], 12.333, 0.01, "max_cps")
    need(nfc["stats"]["max_line_chars"] == 19 and nfc["stats"]["max_lines"] == 2, f"stats {nfc['stats']}")
    need("stress_mark_present" not in codes(nfd["review"]), "French accents were taken for stress marks")


THRESHOLD_CODES = ["line_too_long", "cps_exceeded", "too_many_lines", "cue_too_short", "cue_too_long", "overlap_exceeds"]
THRESHOLD_CUES = [1, 2, 3, 4, 5, 7]


@scenario("subtitles", "S04", "each threshold defect is named once; strict makes them errors")
def s04(ctx: Ctx):
    base = [srt(ctx, "defect_threshold.srt"), "--profile", ctx.prof / "sel-sub.json", "--profile-name", "sel-sub-strict"]
    r = ctx.go(CS, base, 2)
    need(not r.d["errors"] and codes(r.d["review"]) == THRESHOLD_CODES, f"review {codes(r.d['review'])} errors {codes(r.d['errors'])}")
    need([e["cue"] for e in r.d["review"]] == THRESHOLD_CUES, f"cues {[e['cue'] for e in r.d['review']]}")
    need(all(len(e["text_excerpt"]) <= 40 for e in r.d["review"]), "text_excerpt longer than 40")
    need(all(v == "profile" for v in r.d["thresholds"]["sources"].values()), f"sources {r.d['thresholds']['sources']}")
    need(next(e for e in r.d["review"] if e["code"] == "overlap_exceeds")["previous_cue"] == 6, "overlap previous_cue should be 6")
    strict = ctx.go(CS, base + ["--strict-profile"], 1)
    need(codes(strict.d["errors"]) == THRESHOLD_CODES and not strict.d["review"], f"strict errors {codes(strict.d['errors'])}")


@scenario("subtitles", "S05", "explicit generous flags pass and are the recorded source")
def s05(ctx: Ctx):
    flags = ["--max-cps", "100", "--max-line-chars", "100", "--max-lines", "10", "--min-cue-duration", "0", "--max-cue-duration", "100", "--max-overlap", "10"]
    r = ctx.go(CS, [srt(ctx, "defect_threshold.srt")] + flags, 0)
    need(all(v == "cli" for v in r.d["thresholds"]["sources"].values()), f"sources {r.d['thresholds']['sources']}")


@scenario("subtitles", "S06", "structure defects and media bounds")
def s06(ctx: Ctx):
    r = ctx.go(CS, [srt(ctx, "defect_structure.srt")], 1)
    want = {"end_not_after_start", "empty_cue", "order_start_decreases", "timestamp_invalid", "srt_block_malformed"}
    need(want <= set(codes(r.d["errors"])), f"errors {codes(r.d['errors'])}")
    need("sequence_label_not_numeric" in codes(r.d["notes"]), f"notes {codes(r.d['notes'])}")
    need("cue_after_media_end" in codes(ctx.go(CS, [srt(ctx, "late.srt"), "--media", fx(ctx, "A.mp4")], 1).d["errors"]), "cue_after_media_end missing")
    ctx.go(CS, [srt(ctx, "late_ok.srt"), "--media", fx(ctx, "A.mp4")], 0)


@scenario("subtitles", "S07", "stress marks are flagged, never stripped")
def s07(ctx: Ctx):
    path = ctx.srt / "stress_ru.srt"
    before = sha256(path)
    r = ctx.go(CS, [path], 2)
    entry = next((e for e in r.d["review"] if e["code"] == "stress_mark_present"), None)
    need(entry is not None and entry["cue"] == 1, f"review {codes(r.d['review'])}")
    near(r.d["stats"]["max_cps"], 7.0, 0.01, "max_cps")
    need(r.d["stats"]["cues_with_stress_marks"] == 1 and sha256(path) == before, "stress count wrong or the file changed")


@scenario("subtitles", "S08", "UTF-16 and cp1251 files are an encoding verdict")
def s08(ctx: Ctx):
    for name in ("utf16.srt", "cp1251.srt"):
        r = ctx.go(CS, [srt(ctx, name)], 1)
        need(codes(r.d["errors"]) == ["encoding_not_utf8"], f"{name}: {codes(r.d['errors'])}")


@scenario("subtitles", "S09", "hostile sizes: tag bomb is fast, oversize is exit 3, empty is a verdict")
def s09(ctx: Ctx):
    limit = ctx.instant_limit(5.0)
    r = ctx.cli(CS, [srt(ctx, "bomb.srt")], timeout=30)
    need(r.rc in (0, 1, 2) and r.seconds < limit and b"Traceback" not in r.err, f"bomb: exit {r.rc} in {r.seconds:.1f} s (limit {limit:.1f} s)")
    ctx.go(CS, [srt(ctx, "huge.srt")], 3)
    need("srt_empty" in codes(ctx.go(CS, [srt(ctx, "empty.srt")], 1).d["errors"]), "srt_empty missing")


@scenario("subtitles", "S10", "shipped empty profile: structure only, strict refuses")
def s10(ctx: Ctx):
    shipped = TEMPLATES / "subtitle-profiles.json"
    base = [srt(ctx, "clean_ru.srt"), "--profile", shipped, "--profile-name", "ru"]
    need("profile_empty" in codes(ctx.go(CS, base, 0).d["notes"]), "profile_empty note missing")
    entry = next((e for e in ctx.go(CS, base + ["--strict-profile"], 1).d["errors"] if e["code"] == "strict_profile_incomplete"), None)
    need(entry is not None and {"spec_source", "checked_at", "thresholds"} <= set(entry["missing"]), f"entry {entry}")
    ctx.go(CS, [srt(ctx, "clean_ru.srt"), "--profile", TEMPLATES / "loudness-profiles.json", "--profile-name", "reel-house"], 3)
    ctx.go(CS, [srt(ctx, "clean_ru.srt"), "--profile", shipped, "--profile-name", "nope"], 3)


@scenario("subtitles", "S14", "Unicode digits and spaces in a timing line are refused: ffmpeg cannot read such a file (review F-06)")
def s14(ctx: Ctx):
    for name in ("arabic_digits.srt", "nbsp_timing.srt"):
        r = ctx.go(CS, [srt(ctx, name)], 1)
        need("srt_block_malformed" in codes(r.d["errors"]), f"{name}: {codes(r.d['errors'])}")


@scenario("subtitles", "S15", "a missing blank line between cues is an error, not one big cue (review F-07)")
def s15(ctx: Ctx):
    r = ctx.go(CS, [srt(ctx, "glued.srt")], 1)
    need("srt_block_malformed" in codes(r.d["errors"]), f"glued.srt: {codes(r.d['errors'])}")


@scenario("subtitles", "S11", "Arabic text in the report round-trips through cp1251 launch")
def s11(ctx: Ctx):
    r = ctx.go(CS, [srt(ctx, SRT_AR + ".srt"), "--max-line-chars", "20"], 2)
    entry = next((e for e in r.d["review"] if e["code"] == "line_too_long"), None)
    need(entry is not None and entry["text_excerpt"] == ARABIC_21 and r.d["file"].endswith(SRT_AR + ".srt"), f"entry {entry}")


@scenario("subtitles", "S12", "usage errors are exit 3")
def s12(ctx: Ctx):
    f = srt(ctx, "clean_ru.srt")
    for args in ([f, "--strict-profile"], [f, "--max-cps", "-1"], [f, "--max-line-chars", "0"], [f, "--max-cps", "1e2"]):
        ctx.go(CS, args, 3)


@scenario("subtitles", "S13", "--report: atomic, equal to stdout, never silent")
def s13(ctx: Ctx):
    report_file_checks(ctx, CS, [srt(ctx, "clean_ru.srt")], ctx.new_dir("S13"), "clean_ru.srt", ctx.srt / "clean_ru.srt")


# --------------------------------------------------------------------------- suite wiring (review_cut.py)

REVIEW_CUT = SKILLS / "video-montage" / "scripts" / "review_cut.py"


def review(ctx: Ctx, args: list, folder: str, media: str = "A.mp4") -> tuple[Run, str]:
    out = ctx.new_dir(folder)
    r = ctx.run(PLAIN + [str(REVIEW_CUT), str(ctx.fx / media), "-o", str(out)] + [str(a) for a in args], timeout=180)
    need(r.rc == 0, f"review_cut exit {r.rc}: {r.err.decode('utf-8', 'replace')[-300:]}")
    need(b"Traceback" not in r.err, f"review_cut Traceback: {r.err.decode('utf-8', 'replace')[-300:]}")
    return r, r.text("out")


@scenario("wiring", "W01", "review_cut prints the file verdict before the contact sheet")
def w01(ctx: Ctx):
    r, text = review(ctx, [], "W01")
    first = text.find("  \u043f\u0440\u0438\u0451\u043c\u043a\u0430 \u0444\u0430\u0439\u043b\u0430:")
    sheet = text.find("\u043a\u043e\u043d\u0442\u0430\u043a\u0442\u043d\u044b\u0439 \u043b\u0438\u0441\u0442:")
    need(first != -1 and sheet != -1 and first < sheet, "the verdict line must come before the contact sheet line")
    need("\u043f\u0440\u043e\u0444\u0438\u043b\u044c reel-house" in text and "NEEDS_REVIEW" in text, "reel-house profile and NEEDS_REVIEW expected")
    need((ctx.out_root / "W01" / "contact.jpg").is_file() and (ctx.out_root / "W01" / "audio.mp3").is_file(), "contact.jpg or audio.mp3 missing")


@scenario("wiring", "W02", "review_cut survives the Cyrillic file name under cp1251")
def w02(ctx: Ctx):
    review(ctx, [], "W02", media=NAME_RU + ".mp4")


@scenario("wiring", "W03", "profiles are selectable and failures are reported, not hidden")
def w03(ctx: Ctx):
    sound_fail, render_unknown, no_decode = ctx.parallel([
        lambda: review(ctx, ["--loudness-profile", "webinar-house"], "W03a")[1],
        lambda: review(ctx, ["--render-profile", "no-such-profile"], "W03b")[1],
        lambda: review(ctx, ["--no-decode"], "W03c")[1],
    ])
    need("\u0437\u0432\u0443\u043a fail" in sound_fail and "FAIL" in sound_fail, "a -23 LUFS file against webinar-house must read: sound fail, verdict FAIL")
    need("\u0440\u0435\u043d\u0434\u0435\u0440 \u043d\u0435 \u0432\u044b\u043f\u043e\u043b\u043d\u0435\u043d" in render_unknown, "an unknown render profile should read: render not run")
    need("\u0434\u0435\u043a\u043e\u0434\u0438\u0440\u043e\u0432\u0430\u043d\u0438\u0435 \u043f\u0440\u043e\u043f\u0443\u0449\u0435\u043d\u043e" in no_decode, "--no-decode should read: decoding skipped")


@scenario("wiring", "W04", "the import path computed in review_cut.py reaches the gates")
def w04(ctx: Ctx):
    code = ("import sys,pathlib;sys.dont_write_bytecode=True;"
            f"qa=pathlib.Path({str(REVIEW_CUT)!r}).resolve().parents[2]/'video-editor'/'scripts'/'delivery_qa';"
            "sys.path.insert(0,str(qa));import audio_loudness_report,validate_render;print('ok')")
    r = ctx.run(PLAIN + ["-c", code])
    need(r.rc == 0 and r.out.strip() == b"ok", f"import failed: {r.err.decode('utf-8', 'replace')[-200:]}")


@scenario("wiring", "W05", "review_cut launched without -B leaves delivery_qa free of __pycache__")
def w05(ctx: Ctx):
    root = ctx.mini_tree("w05")  # a COPY of review_cut.py next to a copy of delivery_qa, same relative layout as the real tree
    copy = root / "video-montage" / "scripts" / "review_cut.py"
    need(copy.is_file(), "review_cut.py is missing")
    env = {k: v for k, v in ctx.env.items() if k != "PYTHONDONTWRITEBYTECODE"}
    out = ctx.new_dir("W05")
    r = ctx.run([sys.executable, "-X", "utf8=0", str(copy), str(ctx.fx / "A.mp4"), "-o", str(out), "--no-decode", "--tiles", "4"],
                env=env, timeout=120)  # no -B on purpose: the factory roles run it like this
    need(r.rc == 0 and b"Traceback" not in r.err, f"review_cut exit {r.rc}: {r.err.decode('utf-8', 'replace')[-200:]}")
    need(not (root / "video-editor" / "scripts" / "delivery_qa" / "__pycache__").exists(),
         "review_cut.py made Python write __pycache__ into delivery_qa/: sys.dont_write_bytecode must be set before the import")


@scenario("wiring", "W06", "a planted ffprobe.exe/ffmpeg.exe in the working folder never replaces the measurements of review_cut (review F-08)")
def w06(ctx: Ctx):
    if os.name != "nt":
        raise Skip("the current-directory search order is a Windows behaviour")
    planted = ctx.new_dir("w06_planted")
    (planted / "ffprobe.exe").write_bytes(b"")
    (planted / "ffmpeg.exe").write_bytes(b"")
    env = {k: v for k, v in ctx.env.items() if k.upper() != "NODEFAULTCURRENTDIRECTORYINEXEPATH"}
    out = ctx.new_dir("W06")
    r = ctx.run(PLAIN + [str(REVIEW_CUT), str(ctx.fx / "A.mp4"), "-o", str(out), "--no-decode", "--tiles", "4"], cwd=planted, env=env, timeout=180)
    text = r.text("out")
    need(r.rc == 0 and b"Traceback" not in r.err, f"review_cut exit {r.rc}: {r.err.decode('utf-8', 'replace')[-300:]}")
    silent_line = "ЗВУКОВОЙ ДОРОЖКИ НЕТ"
    need(silent_line not in text, "the planted program answered instead of ffprobe: the file with sound was taken for a silent one")
    need("профиль reel-house" in text and (out / "contact.jpg").is_file(), "the real tools did not run")


# --------------------------------------------------------------------------- suite docs (static)

def text_of(relative: str) -> str:
    path = SKILLS / relative
    need(path.is_file(), f"missing file: {relative}")
    return path.read_text(encoding="utf-8")


SKILL_PATH = re.compile(r"(?:./skills/|~/\.claude/skills/|\$\{SK\}/|(?<![\w./-]))"
                        r"((?:video-editor|video-montage|video-generation|video-factory-pipeline)/[A-Za-z0-9_./-]+)")


@scenario("docs", "D01", "factory wiring: stage files and reel-factory.js name the verdict, cited paths exist")
def d01(ctx: Ctx):
    stage8 = text_of("video-factory-pipeline/references/stage-8-qc.md")
    stage7 = text_of("video-factory-pipeline/references/stage-7-editor.md")
    reel = text_of("video-montage/workflows/reel-factory.js")
    verdict = "\u0432\u0435\u0440\u0434\u0438\u043a\u0442 \u0444\u0430\u0439\u043b\u0430"
    need("review_cut.py" in stage8 and verdict in stage8, "stage-8-qc.md must name review_cut.py and the file verdict")
    need("reel-house" in stage7 and "\u0432\u0435\u0449\u0430\u0442\u0435\u043b\u044c\u043d\u043e\u0439 \u043d\u043e\u0440\u043c\u0435" not in stage7, "stage-7-editor.md must name reel-house and drop the broadcast norm")
    need("review_cut.py" in reel and verdict in reel, "reel-factory.js must name review_cut.py and the file verdict")
    missing = []
    for label, body in (("stage-8-qc.md", stage8), ("stage-7-editor.md", stage7), ("reel-factory.js", reel)):
        for match in SKILL_PATH.finditer(body):
            cited = match.group(1).rstrip(".,;:)'\"`")
            follower = body[match.end(1):match.end(1) + 1]
            if any(ch in cited for ch in "<>*{}") or cited.endswith(("/", "-", "_")) or follower in ("$", "{", "<", "*", "[", "%"):
                continue  # a template or a glob such as stage-${n}: the path is not spelled out, so there is nothing to look up
            if not (SKILLS / cited).exists():
                missing.append(f"{label}: {cited}")
    need(not missing, "cited paths do not exist: " + "; ".join(sorted(set(missing))[:4]))


@scenario("docs", "D02", "technique count in prose equals the catalog (108)")
def d02(ctx: Ctx):
    count = len(json.loads(text_of("video-montage/scripts/techniques.json")))
    montage = re.search(r"\u041a\u0430\u0442\u0430\u043b\u043e\u0433 \u043f\u0440\u0438\u0451\u043c\u043e\u0432\*\* \u2014 (\d+) \u0437\u0430\u043f\u0438\u0441\u0435\u0439", text_of("video-montage/SKILL.md"))
    factory = re.search(r"techniques\.json`, (\d+) \u0437\u0430\u043f\u0438\u0441\u0435\u0439", text_of("video-factory-pipeline/SKILL.md"))
    need(montage is not None and factory is not None, "a count anchor was not found in video-montage or video-factory-pipeline SKILL.md")
    need(int(montage.group(1)) == count == int(factory.group(1)) == 108, f"montage says {montage.group(1)}, factory says {factory.group(1)}, catalog has {count}, expected 108")


@scenario("docs", "D03", "no Sora residue in the factory and montage skills")
def d03(ctx: Ctx):
    pattern = re.compile(r"\bsora\b", re.I)
    hits = []
    for top in ("video-factory-pipeline", "video-montage"):
        for path in sorted((SKILLS / top).rglob("*")):
            if not path.is_file() or ".bak-" in path.name or "__pycache__" in path.parts or path.suffix.lower() not in (".md", ".json", ".js", ".py", ".txt", ".html", ".csv", ".yml", ".yaml"):
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if pattern.search(line):
                    hits.append(f"{path.relative_to(SKILLS).as_posix()}:{number}")
    need(not hits, "Sora residue at " + ", ".join(hits[:5]) + (f" (+{len(hits) - 5})" if len(hits) > 5 else ""))


@scenario("docs", "D04", "video-editor pointers, reference files and license record exist")
def d04(ctx: Ctx):
    skill = text_of("video-editor/SKILL.md")
    for needle in ("references/qa-delivery.md", "references/rights-and-publication.md", "delivery_qa/selftest.py"):
        need(needle in skill, f"video-editor/SKILL.md does not mention {needle}")
    for name in ("qa-delivery.md", "rights-and-publication.md"):
        lines = len(text_of(f"video-editor/references/{name}").splitlines())
        need(40 <= lines <= 100, f"references/{name} has {lines} lines, expected 40-100")
    need((SKILL_DIR / "LICENSE-manus-video-kit.txt").is_file(), "LICENSE-manus-video-kit.txt is missing at the skill root")


# --------------------------------------------------------------------------- runner

class SelfTestParser(argparse.ArgumentParser):
    def error(self, message: str):
        sys.stderr.write("ERROR: " + message + "\n")
        sys.exit(3)


def build_parser() -> SelfTestParser:
    ap = SelfTestParser(prog="selftest.py", formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False,
                        description="Self-test of the delivery_qa gates: builds synthetic media with ffmpeg and runs the real\n"
                                    "scripts as black boxes in the cp1251 environment where the kit crashes. Exit 0 all passed,\n"
                                    "1 any failure (including 'trap not armed'), 3 cannot run.\n\n"
                                    "Examples:\n  selftest.py\n  selftest.py --suite encoding,render --tmp-root D:/tmp\n  selftest.py --list",
                        epilog="Run it after ANY edit of delivery_qa/. Gate for pointer edits: --suite encoding,parity,render,loudness,subtitles,wiring\n"
                               "Fixtures go to the system temp folder: set TEMP to a folder on D: or pass --tmp-root (C: ran out of space on 2026-10-12).")
    ap.add_argument("--suite", default="all", metavar="LIST", help="comma list of: " + ", ".join(SUITES) + " (default all)")
    ap.add_argument("--tmp-root", metavar="DIR", help="where the run folder goes (default: the system temp folder)")
    ap.add_argument("--watchdog", type=int, default=WATCHDOG_S, metavar="SECONDS",
                    help=f"hard budget for the whole run (default {WATCHDOG_S}; raise it on a loaded machine)")
    ap.add_argument("--keep", action="store_true", help="keep the run folder")
    ap.add_argument("--list", action="store_true", help="print scenario ids and titles and exit (needs no ffmpeg)")
    return ap


def pick_suites(text: str) -> list[str]:
    if text == "all":
        return list(SUITES)
    chosen = [part.strip() for part in text.split(",") if part.strip()]
    unknown = [c for c in chosen if c not in SUITES]
    if unknown or not chosen:
        sys.stderr.write(f"ERROR: unknown suite {unknown or text!r}; known: {', '.join(SUITES)}\n")
        sys.exit(3)
    return [s for s in SUITES if s in chosen]


def execute(entry: dict, ctx: Ctx) -> tuple[str, str]:
    """Run one scenario; returns (status, reason) with status PASS, FAIL or SKIP."""
    try:
        entry["fn"](ctx)
        return "PASS", ""
    except Fail as exc:
        return "FAIL", str(exc)
    except Skip as exc:
        return "SKIP", str(exc)
    except Exception as exc:  # noqa: BLE001 - a crashing scenario is a failed scenario
        return "FAIL", f"scenario crashed: {type(exc).__name__}: {exc}"


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
        except (AttributeError, ValueError, OSError):
            pass
    args = build_parser().parse_args(argv)
    if not 60 <= args.watchdog <= 7200:
        sys.stderr.write("ERROR: --watchdog must be between 60 and 7200 seconds\n")
        return 3
    suites = pick_suites(args.suite)
    ordered = [e for suite in SUITES for e in REGISTRY if e["suite"] == suite]
    if args.list:
        for e in ordered:
            print(f"{e['id']}  [{e['suite']}]  {e['title']}")
        print(f"{len(ordered)} scenarios")
        return 0

    started = time.monotonic()
    root = Path(args.tmp_root) if args.tmp_root else Path(tempfile.gettempdir())
    try:
        root.mkdir(parents=True, exist_ok=True)
        free_mb = shutil.disk_usage(root).free // (1 << 20)
    except OSError as exc:
        sys.stderr.write(f"ERROR: cannot use {root}: {exc}\n")
        return 3
    if free_mb < MIN_FREE_MB:
        sys.stderr.write(f"ERROR: only {free_mb} MB free in {root}; need {MIN_FREE_MB} MB (try --tmp-root D:/...)\n")
        return 3
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        sys.stderr.write("ERROR: ffmpeg and ffprobe must be on PATH\n")
        return 3
    base = root / f"delivery_qa_selftest_{os.getpid()}_{int(time.time())}"
    ctx = Ctx(base, started + args.watchdog)
    results: dict[str, tuple[str, str]] = {}
    passed = failed = skipped = 0
    printed: set[str] = set()

    def show(entry: dict, status: str, reason: str) -> None:
        nonlocal passed, failed, skipped
        line = {"PASS": f"PASS {entry['id']} {entry['title']}",
                "FAIL": f"FAIL {entry['id']} {entry['title']}: {reason}",
                "SKIP": f"SKIP {entry['id']} {reason}"}[status]
        print(line, flush=True)
        printed.add(entry["id"])
        passed, failed, skipped = passed + (status == "PASS"), failed + (status == "FAIL"), skipped + (status == "SKIP")

    def finish() -> int:
        for note in ctx.notes:
            print(f"NOTE {note}")
        print(f"selftest: {passed} passed, {failed} failed, {skipped} skipped in {time.monotonic() - started:.0f} s", flush=True)
        if failed or args.keep:
            print(f"run folder kept: {base}", flush=True)
        else:
            shutil.rmtree(base, ignore_errors=True)
        return 1 if failed else 0

    by_id = {e["id"]: e for e in REGISTRY}
    # E00 always runs first and stops everything when the trap is not armed: no opt-out.
    status, reason = execute(by_id["E00"], ctx)
    show(by_id["E00"], status, reason)
    if status != "PASS":
        return finish()

    plan = [e for e in ordered if e["suite"] in suites and e["id"] != "E00" and not e["last"]]
    needs_media = any(e["suite"] in ("encoding", "render", "loudness", "subtitles", "wiring") for e in plan)
    try:
        if needs_media:
            ctx.build_fixtures()
        if TEMPLATES.is_dir():
            ctx.write_profiles()
        ctx.write_subtitles()
    except Exception as exc:  # noqa: BLE001 - a fixture that cannot be built means nothing below is trustworthy
        print(f"FAIL FIXTURES fixture build: {type(exc).__name__}: {exc}", flush=True)
        failed += 1
        return finish()

    # The oracle gates the loudness suite; serial scenarios (in-process import) run in the main thread before the pool.
    for entry in plan:
        if entry["id"] == "L00":
            results["L00"] = execute(entry, ctx)
    for entry in plan:
        if entry["serial"] and entry["id"] not in results:
            results[entry["id"]] = ("SKIP", "oracle fixture broken") if (entry["suite"] == "loudness" and not ctx.oracle_ok) else execute(entry, ctx)
    with concurrent.futures.ThreadPoolExecutor(max_workers=POOL_WORKERS) as pool:
        futures = {}
        for entry in plan:
            if entry["id"] in results:
                continue
            if entry["suite"] == "loudness" and not ctx.oracle_ok:
                results[entry["id"]] = ("SKIP", "oracle fixture broken")
            else:
                futures[entry["id"]] = pool.submit(execute, entry, ctx)
        for entry in plan:
            if entry["id"] in futures:
                results[entry["id"]] = futures[entry["id"]].result()
            show(entry, *results[entry["id"]])
    # Scenarios marked last (E07) run after everything on every run: no gate may have touched a fixture or left debris.
    for entry in ordered:
        if entry["last"]:
            show(entry, *execute(entry, ctx))
    return finish()


if __name__ == "__main__":
    sys.exit(main())
