#!/usr/bin/env python3
"""Jev & Liquid d1 (System One) — typed decisions in ~0.3 s instead of a generated answer.

System One models do not write text. They take state (text, JSON, or images) plus typed
questions and return calibrated probabilities: yes/no (Noul), one-of-N (Choice, up to 255
options), a rubric level (Score, 2–10 levels), or a bounding box (Box, Jev 1.14+).
All questions are answered in one parallel pass.

Routes:
- `typesafe` (default, TYPESAFE_API_KEY): direct TypeSafe API (`jev-latest` / `jev-1.13.0`).
- `jev-1.14` (TYPESAFE_API_KEY): direct TypeSafe API with `jev-1.14.0` (supports Box & images).
- `gemini` / `gd1` (GOOGLE_API_KEY): Google Gemini Decisions API (`POST /v1beta/decisions`), model
  `models/gemini-decision-1`: text + images, PDF, audio, video; 1–1000 questions; no Box.
- `d1-ultra` (OPENROUTER_API_KEY): Liquid AI `liquid/d1-ultra` via OpenRouter (text + images, 6x fewer RU tokens).
- `d1` (OPENROUTER_API_KEY): Liquid AI `liquid/d1` via OpenRouter (text + images, $0.02/M input).
- `liquid` (LIQUID_API_KEY): direct Liquid AI API (`d1-ultra` / `d1` on api.liquid.ai).
- `openrouter` (OPENROUTER_API_KEY): OpenRouter System One endpoint (`typesafe/jev-1.13` by default).
There is no silent fallback between routes.

    python jev_client.py ask "Письмо требует ответа сегодня?" --state "текст письма"
    python jev_client.py --route d1-ultra ask "Слайд в стиле скетча?" --image slide.png
    python jev_client.py --route gemini ask "Это счёт на оплату?" --file invoice.pdf
    python jev_client.py choose "Какой отдел?" billing technical sales --state "..."
    python jev_client.py score "Насколько клиент зол?" спокоен раздражён "в ярости" --state "..."
    python jev_client.py --route jev-1.14 box "the main title heading" --image slide.png
    python jev_client.py rank "почему бот молчит" --candidates cands.json   # {name: description}
    python jev_client.py raw request.json          # full API body, printed back as JSON
    python jev_client.py selftest
    python jev_client.py --route gemini selftest

Client limits, checked before the key is read or the network is touched: non-empty
instructions, unique non-empty Choice labels, finite JSON only, and the limits of the route —
1–64 questions, Score 2–10 levels, request body ≤ 128000 bytes (≤ 4500000 bytes when images
are attached, up to 8 images); on `gemini` 1–1000 questions, Choice 2–255 options, Score 2–255
levels, question keys [A-Za-z0-9_-]{1,64}, option keys ≤ 128 characters, body ≤ 8 MB of text
or ≤ 100 MB with media. Responses are validated; a malformed one raises JevError.

Credentials: only the one key the chosen route needs is read — from the environment or
from ~/.claude/.credentials.master.env — and os.environ is never modified.
"""
from __future__ import annotations

import argparse
import base64
import http.client
import io
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

PRICE_PER_TOKEN = 0.042 / 1_000_000   # input only; output tokens are free
MAX_CHOICE_OPTIONS = 255
MAX_QUESTIONS = 64
MAX_BYTES = 128_000                   # text request body and response body, each
MAX_IMAGE_BYTES = 4_500_000           # request body limit when images are attached (4.5 MB)
MAX_IMAGES = 8
RETRY_STATUSES = {429, 529}           # rate limit / overloaded; nothing else is retried
RETRY_BUDGET_S = 5.0                  # total sleep across all retries of one call
ERROR_BODY_CHARS = 200
PROB_SUM_TOLERANCE = 0.02
# The API rounds every probability to 2 decimals (real 4-option answers sum to 0.99),
# so the sum can drift by up to 0.005 per label; widen the tolerance accordingly.
PROB_ROUNDING_PER_LABEL = 0.005
# Cloudflare in front of api.typesafe.ai has banned the default "Python-urllib/x.y"
# UA with 403 "error code: 1010" — always send an explicit one.
USER_AGENT = "jev-client/1.0 (+claude-code)"
CREDENTIALS_FILE = Path.home() / ".claude" / ".credentials.master.env"
MAX_SCORE_LEVELS = 10                 # every route but gemini

# Google Gemini Decisions API. The limits are the API reference's, and each one was hit live with
# an HTTP 400 on 12.11.2026: 1–1000 questions, Choice 2–255 options, Score 2–255 levels, question
# keys of [A-Za-z0-9_-]{1,64}, option keys of 1–128 characters / 512 UTF-8 bytes without spaces
# at the edges, control characters or non-ASCII spaces. Text only where TypeSafe also takes JSON.
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
GEMINI_PRICE_PER_TOKEN = 0.10 / 1_000_000   # paid tier, input only; the free tier costs nothing
GEMINI_MAX_QUESTIONS = 1000
GEMINI_MAX_LEVELS = 255
GEMINI_MAX_OPTION_CHARS, GEMINI_MAX_OPTION_BYTES = 128, 512
GEMINI_MAX_TEXT_BYTES = 8_000_000     # no media: a 262,144-token context never takes more
GEMINI_MAX_MEDIA_BYTES = 100_000_000  # inline media per request (the API allows PDFs 50 MB)
GEMINI_MAX_RESPONSE_BYTES = 32_000_000  # an answer to any request that fits the context is smaller
GEMINI_RETRY_STATUSES = {429, 503}    # rate limit / model overloaded: nothing was evaluated
GEMINI_QUESTION_KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")
# control, format and separator characters; the plain ASCII space is the one separator allowed
GEMINI_BAD_LABEL_CATEGORIES = {"Cc", "Cf", "Zs", "Zl", "Zp"}
GEMINI_BLOCK_TYPES = {"text", "image", "audio", "video", "document"}
# file extension -> (content block type, MIME type the API accepts); the API refuses
# application/octet-stream, so an unknown extension is refused here instead of guessed.
GEMINI_MEDIA = {
    ".png": ("image", "image/png"), ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"), ".webp": ("image", "image/webp"),
    ".gif": ("image", "image/gif"), ".heic": ("image", "image/heic"),
    ".heif": ("image", "image/heif"), ".bmp": ("image", "image/bmp"),
    ".tif": ("image", "image/tiff"), ".tiff": ("image", "image/tiff"),
    ".pdf": ("document", "application/pdf"),
    ".wav": ("audio", "audio/wav"), ".mp3": ("audio", "audio/mp3"),
    ".aif": ("audio", "audio/aiff"), ".aiff": ("audio", "audio/aiff"),
    ".aac": ("audio", "audio/aac"), ".ogg": ("audio", "audio/ogg"),
    ".flac": ("audio", "audio/flac"), ".m4a": ("audio", "audio/m4a"),
    ".opus": ("audio", "audio/opus"),
    ".mp4": ("video", "video/mp4"), ".mpeg": ("video", "video/mpeg"),
    ".mpg": ("video", "video/mpeg"), ".mov": ("video", "video/mov"),
    ".avi": ("video", "video/avi"), ".webm": ("video", "video/webm"),
    ".wmv": ("video", "video/wmv"), ".flv": ("video", "video/x-flv"),
    ".3gp": ("video", "video/3gpp"),
}

# route name -> (endpoint, key variable, default model)
ROUTES = {
    "typesafe": ("https://api.typesafe.ai/v1/systemone", "TYPESAFE_API_KEY", "jev-latest"),
    "jev-1.14": ("https://api.typesafe.ai/v1/systemone", "TYPESAFE_API_KEY", "jev-1.14.0"),
    "gemini": (GEMINI_URL, "GOOGLE_API_KEY", "models/gemini-decision-1"),
    "gd1": (GEMINI_URL, "GOOGLE_API_KEY", "models/gemini-decision-1"),
    # OpenRouter pins a dated build; there is no -latest alias there.
    "openrouter": ("https://openrouter.ai/api/v1/systemone", "OPENROUTER_API_KEY",
                   "typesafe/jev-1.13"),
    "d1-ultra": ("https://openrouter.ai/api/v1/systemone", "OPENROUTER_API_KEY",
                 "liquid/d1-ultra"),
    "d1": ("https://openrouter.ai/api/v1/systemone", "OPENROUTER_API_KEY",
           "liquid/d1"),
    "liquid": ("https://api.liquid.ai/decisions/v1/systemone", "LIQUID_API_KEY",
               "d1-ultra"),
}
DEFAULT_ROUTE = "typesafe"

OPENROUTER_MODEL_ALIASES = {
    "d1-ultra": "liquid/d1-ultra",
    "d1": "liquid/d1",
    "jev-1.13": "typesafe/jev-1.13",
    "jev-1.13.0": "typesafe/jev-1.13",
    "jev-1.14": "typesafe/jev-1.14",
    "jev-1.14.0": "typesafe/jev-1.14",
}


class JevError(RuntimeError):
    """JevError(status, body) after an HTTP exchange, JevError(message) otherwise."""

    def __init__(self, status: int | str, body: str | None = None):
        if body is None:
            status, body, msg = 0, str(status), str(status)
        else:
            msg = f"Jev HTTP {status}: {body[:ERROR_BODY_CHARS]}"
        super().__init__(msg)
        self.status, self.body = status, body


class JevInputError(JevError, ValueError):
    """Invalid request, rejected before any key is read or any byte is sent."""


def _require(cond, message: str) -> None:
    if not cond:
        raise JevInputError(message)


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _content(value) -> bool:
    """Instructions, Score levels, Choice descriptions and Noul criteria: the API also takes
    a JSON object or array there (e.g. a level as {"what": ..., "examples": [...]})."""
    return _text(value) or (isinstance(value, (dict, list)) and bool(value))


def _prob(value, high: float = 1.0) -> bool:
    return (type(value) in (int, float) and math.isfinite(value)
            and 0 <= value <= high)


# --- credentials and route --------------------------------------------------

def _key(name: str) -> str:
    """One variable: the environment first, then the credentials file. No side effects."""
    value = (os.environ.get(name) or "").strip()
    if value:
        return value
    try:
        lines = CREDENTIALS_FILE.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return ""
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, val = line.partition("=")
        if sep and key.strip() == name:
            return val.strip().strip('"').strip("'")
    return ""


def _route_name(route: str | None = None) -> tuple[str, bool]:
    """(route name, chosen explicitly?). The argument wins over JEV_ROUTE."""
    explicit = route or os.environ.get("JEV_ROUTE") or None
    name = (explicit or DEFAULT_ROUTE).strip().lower()
    _require(name in ROUTES, f"unknown route {name!r}; use one of: {', '.join(ROUTES)}")
    return name, bool(explicit)


def _is_gemini(url: str) -> bool:
    return "generativelanguage.googleapis.com" in url


def _route_key(name: str, explicit: bool) -> str:
    """The key of exactly this route. Never switches routes on its own."""
    var = ROUTES[name][1]
    key = _key(var)
    if not key:
        hint = ("; OpenRouter is used only when chosen explicitly: route='openrouter', "
                "--route openrouter or JEV_ROUTE=openrouter" if not explicit else "")
        raise JevError(f"no {var} in the environment or in {CREDENTIALS_FILE}{hint}")
    return key


# --- question builders ------------------------------------------------------

def noul(instructions, yes=None, no=None) -> dict:
    _require(_content(instructions), "Noul instructions must be non-empty text or a JSON object/array")
    q = {"type": "noul", "instructions": instructions}
    if yes or no:
        q["criteria"] = {k: v for k, v in (("true", yes), ("false", no)) if v}
    return q


def choice(instructions, options) -> dict:
    """options: any iterable of names, or {name: description or None}."""
    _require(_content(instructions), "Choice instructions must be non-empty text or a JSON object/array")
    if not isinstance(options, (dict, str, bytes)) and hasattr(options, "__iter__"):
        options = list(options)  # set, dict_keys, generator
    if isinstance(options, list):
        _require(all(_text(o) for o in options), "Choice labels must be non-empty text")
        _require(len(set(options)) == len(options), "Choice labels must be unique")
        crit = {o: None for o in options}
    else:
        crit = options
    _require(isinstance(crit, dict) and crit,
             "Choice needs at least one option: an iterable of labels or {label: description}")
    if len(crit) > MAX_CHOICE_OPTIONS:
        raise JevInputError(f"Choice takes at most {MAX_CHOICE_OPTIONS} options, got "
                            f"{len(crit)} — use rank(), which splits the roster")
    _require(all(_text(k) for k in crit), "Choice labels must be non-empty text")
    _require(all(v is None or _content(v) for v in crit.values()),
             "Choice descriptions must be None, text or a JSON object/array")
    return {"type": "choice", "instructions": instructions, "criteria": crit}


def score(instructions, levels: list) -> dict:
    """levels from lowest to highest: 2–255 (gemini); every other route takes 2–10, which
    system_one checks before the key is read."""
    _require(_content(instructions), "Score instructions must be non-empty text or a JSON object/array")
    _require(isinstance(levels, (list, tuple)) and 2 <= len(levels) <= GEMINI_MAX_LEVELS,
             f"Score needs 2–{MAX_SCORE_LEVELS} levels ({GEMINI_MAX_LEVELS} on route gemini)")
    _require(all(_content(v) for v in levels),
             "Score levels must be non-empty text or JSON objects/arrays")
    return {"type": "score", "instructions": instructions, "criteria": list(levels)}


def box(instructions) -> dict:
    """Bounding-box question (Jev 1.14+): returns {top, bottom, left, right} in [0, 1]."""
    _require(_content(instructions), "Box instructions must be non-empty text or a JSON object/array")
    return {"type": "box", "instructions": instructions}


NOUL_KEYS = {"true", "false"}
GEMINI_NOUL_KEYS = {"true_description", "false_description"}   # the Decisions API's own names


def validate_questions(questions, route: str | None = None) -> None:
    """Re-run the builder checks on a questions dict (also covers raw requests), plus the limits of
    the route that will carry it — with route=None, the route system_one would pick."""
    gemini = _is_gemini(ROUTES[_route_name(route)[0]][0])
    most = GEMINI_MAX_QUESTIONS if gemini else MAX_QUESTIONS
    _require(isinstance(questions, dict) and 1 <= len(questions) <= most,
             f"Provide 1–{most} questions")
    for name, q in questions.items():
        _require(_text(name) and isinstance(q, dict), f"Invalid question {name!r}")
        kind, crit = q.get("type"), q.get("criteria")
        if kind == "noul":
            noul(q.get("instructions"))
            _require(crit is None or (isinstance(crit, dict) and crit
                                      and (set(crit) <= NOUL_KEYS
                                           or (gemini and set(crit) <= GEMINI_NOUL_KEYS))
                                      and all(_content(v) for v in crit.values())),
                     f"Noul criteria of {name!r} must be {{'true'|'false': text or JSON}}"
                     + (" or {'true_description'|'false_description': text}" if gemini else ""))
        elif kind == "choice":
            _require(isinstance(crit, dict), f"Choice criteria of {name!r} must be an object")
            if gemini:   # a blank description is the Decisions API's own "no description"
                crit = {k: None if isinstance(v, str) and not v.strip() else v
                        for k, v in crit.items()}
            choice(q.get("instructions"), crit)
        elif kind == "score":
            score(q.get("instructions"), crit)
            _require(gemini or len(crit) <= MAX_SCORE_LEVELS,
                     f"Score {name!r} has {len(crit)} levels: this route takes 2–{MAX_SCORE_LEVELS} "
                     f"(route gemini takes up to {GEMINI_MAX_LEVELS})")
        elif kind == "box":
            box(q.get("instructions"))
            _require(crit is None, f"Box question {name!r} takes no criteria")
            _require(not gemini, f"Box question {name!r}: Gemini has no Box — use --route jev-1.14")
        else:
            raise JevInputError(f"Unsupported question type {kind!r} in {name!r}")
        if gemini:
            _gemini_rules(name, q)


def _gemini_rules(name: str, q: dict) -> None:
    """What the Decisions API refuses on top of the shared checks (a 400 each, seen live)."""
    _require(GEMINI_QUESTION_KEY.fullmatch(name),
             f"Gemini question keys are 1–64 characters of A-Z a-z 0-9 _ -, got {name[:80]!r}")
    if q["type"] != "choice":
        return
    labels = q["criteria"]
    _require(len(labels) >= 2, f"Gemini Choice {name!r} needs 2–{MAX_CHOICE_OPTIONS} options, "
                               f"got {len(labels)}")
    for label in labels:
        _gemini_label(label, name)


def _gemini_label(label: str, name: str) -> None:
    """Option key rules: code points are counted (129 emoji fail, 128 pass); tabs, newlines,
    ZWJ / zero-width space / soft hyphen (Cf) and non-ASCII spaces fail, accents and CJK pass."""
    _require(len(label) <= GEMINI_MAX_OPTION_CHARS
             and len(label.encode("utf-8", "surrogatepass")) <= GEMINI_MAX_OPTION_BYTES
             and label == label.strip()
             and not any(c != " " and unicodedata.category(c) in GEMINI_BAD_LABEL_CATEGORIES
                         for c in label),
             f"Gemini option {label[:40]!r} of {name!r}: 1–{GEMINI_MAX_OPTION_CHARS} characters, "
             "no spaces at the edges, no control or format characters, no non-ASCII spaces")


# --- multimodal images ------------------------------------------------------

def _sniff_format(raw: bytes) -> str:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    raise JevInputError("Unsupported image format: need PNG, JPEG, WebP or GIF")


def encode_image(img: str | bytes | Path, *, resize_max: int | None = None) -> tuple[str, str, str]:
    """Encode an image (path, bytes, or data:image/...;base64,...) -> (fmt, b64, data_url)."""
    if isinstance(img, str) and img.startswith("data:image/"):
        head, sep, b64 = img.partition(";base64,")
        fmt = head[len("data:image/"):].strip().lower()
        if fmt == "jpg":
            fmt = "jpeg"
        _require(bool(sep) and fmt in {"png", "jpeg", "webp", "gif"} and bool(b64.strip()),
                 "Invalid data:image/...;base64,... string")
        try:
            raw = base64.b64decode(b64, validate=True)
        except Exception:
            raise JevInputError("Invalid base64 payload in data URL") from None
    elif isinstance(img, (bytes, bytearray)):
        raw = bytes(img)
        _require(bool(raw), "Image bytes must not be empty")
        fmt = _sniff_format(raw)
    elif isinstance(img, (str, Path)):
        p = Path(img)
        try:
            size = p.stat().st_size
        except OSError as e:
            raise JevInputError(f"Cannot read image {p}: {e}") from None
        _require(size <= GEMINI_MAX_MEDIA_BYTES,
                 f"Image file {p} is {size} bytes, over the {GEMINI_MAX_MEDIA_BYTES} byte limit")
        try:
            raw = p.read_bytes()
        except OSError as e:
            raise JevInputError(f"Cannot read image {p}: {e}") from None
        _require(bool(raw), f"Image file {p} is empty")
        fmt = _sniff_format(raw)
    else:
        raise JevInputError(f"Image must be a file path, bytes or data URL, got {type(img).__name__}")

    if resize_max is not None and resize_max > 0:
        try:
            from PIL import Image, ImageOps
            with Image.open(io.BytesIO(raw)) as im:
                im = ImageOps.exif_transpose(im)
                w, h = im.size
                if max(w, h) > resize_max or min(w, h) < 280:
                    if max(w, h) > resize_max:
                        im.thumbnail((resize_max, resize_max))
                    w2, h2 = im.size
                    if min(w2, h2) < 280:
                        scale = 280.0 / max(1, min(w2, h2))
                        im = im.resize((max(280, round(w2 * scale)), max(280, round(h2 * scale))))
                    buf = io.BytesIO()
                    save_fmt = "PNG" if fmt == "png" else "JPEG"
                    if save_fmt == "JPEG" and im.mode not in ("RGB", "L"):
                        im = im.convert("RGB")
                    im.save(buf, format=save_fmt, **({"quality": 90} if save_fmt == "JPEG" else {}))
                    raw = buf.getvalue()
                    fmt = "png" if save_fmt == "PNG" else "jpeg"
        except ImportError:
            pass

    b64_clean = base64.b64encode(raw).decode("ascii")
    return fmt, b64_clean, f"data:image/{fmt};base64,{b64_clean}"


def _attach_images(payload: dict, images: list, url: str) -> None:
    """Mutate `payload` in-place to attach `images` using the endpoint's native format."""
    _require(isinstance(images, (list, tuple)) and 1 <= len(images) <= MAX_IMAGES,
             f"Provide 1–{MAX_IMAGES} images")
    if "openrouter.ai" in url:
        encoded = [encode_image(img) for img in images]
        st = payload["state"]
        text_part = st if isinstance(st, str) else json.dumps(st, ensure_ascii=False, allow_nan=False)
        parts = [{"type": "text", "text": text_part}]
        for _, _, data_url in encoded:
            parts.append({"type": "image_url", "image_url": {"url": data_url}})
        payload["state"] = parts
    elif "api.liquid.ai" in url:
        payload["images"] = [encode_image(img)[2] for img in images]
    else:
        # TypeSafe direct API: top-level `assets` map + references in `state`.
        encoded = [encode_image(img, resize_max=1568) for img in images]
        assets = dict(payload.get("assets") or {})
        refs = []
        for idx, (fmt, b64, _) in enumerate(encoded):
            fmt_ts = "jpg" if fmt == "jpeg" else fmt
            _require(fmt_ts in ("png", "jpg"),
                     f"TypeSafe direct route only accepts PNG or JPEG images, got {fmt!r}")
            ref = f"img_{idx}"
            assets[ref] = {"type": "image", "format": fmt_ts, "data_base64": b64}
            refs.append(ref)
        payload["assets"] = assets
        blob = json.dumps({"s": payload["state"], "q": payload["questions"]}, ensure_ascii=False)
        missing = [r for r in refs if r not in blob]
        if missing:
            st = payload["state"]
            if isinstance(st, dict):
                payload["state"] = {**st, "_images": missing}
            else:
                payload["state"] = {"state": st, "images": missing}


# --- Gemini Decisions API ---------------------------------------------------

def _json_text(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as e:
        raise JevInputError(f"state and questions must be finite JSON: {e}") from None


def _gemini_text(value) -> str:
    """Gemini takes text where TypeSafe also takes JSON: an object or array goes as its JSON text."""
    return value if isinstance(value, str) else _json_text(value)


def _text_block(value) -> bool:
    return isinstance(value, dict) and value.get("type") == "text" and _text(value.get("text"))


def _gemini_question(q: dict) -> dict:
    """One question in the Decisions API form: Noul criteria true_description / false_description,
    a missing Choice description is "" (the SDK's "no description"), JSON content becomes text."""
    kind, instr = q["type"], q["instructions"]
    if not (isinstance(instr, str) or _text_block(instr)
            or (isinstance(instr, list) and instr and all(_text_block(b) for b in instr))):
        instr = _json_text(instr)
    out: dict = {"type": kind, "instructions": instr}
    if kind == "noul":
        if q.get("criteria"):
            out["criteria"] = {(k if k in GEMINI_NOUL_KEYS else f"{k}_description"): _gemini_text(v)
                               for k, v in q["criteria"].items()}
    elif kind == "choice":
        out["criteria"] = {k: "" if v is None else _gemini_text(v)
                           for k, v in q["criteria"].items()}
    else:
        out["criteria"] = [_gemini_text(v) for v in q["criteria"]]
    return out


def _sniff_media(raw: bytes) -> tuple[str, str] | None:
    try:
        return "image", f"image/{_sniff_format(raw)}"
    except JevInputError:
        return ("document", "application/pdf") if b"%PDF-" in raw[:1024] else None


def _gemini_media(item) -> dict:
    """A file path, bytes (PDF, PNG, JPEG, WebP or GIF by signature) or a ready input block, such as
    {"type": "document", "uri": "https://…", "mime_type": "application/pdf"}, passed as is."""
    if isinstance(item, dict):
        btype = item.get("type")
        _require(btype in GEMINI_BLOCK_TYPES,
                 f"Content block type must be one of: {', '.join(sorted(GEMINI_BLOCK_TYPES))}")
        if btype == "text":
            _require(_text(item.get("text")), "Text content block needs non-empty 'text'")
        else:
            _require(any(_text(item.get(k)) for k in ("data", "uri", "file_uri")),
                     f"{btype} content block needs non-empty 'data', 'uri' or 'file_uri'")
        return item
    if isinstance(item, (bytes, bytearray)):
        raw, kind_mime, label = bytes(item), None, "bytes"
    elif isinstance(item, (str, Path)):
        p = Path(item)
        kind_mime, label = GEMINI_MEDIA.get(p.suffix.lower()), str(p)
        if kind_mime is None:
            raise JevInputError(f"Unsupported file type {p.suffix or p.name!r}: "
                                f"use one of {' '.join(sorted(GEMINI_MEDIA))}")
        try:
            size = p.stat().st_size
        except OSError as e:
            raise JevInputError(f"Cannot read file {p}: {e}") from None
        _require(size <= GEMINI_MAX_MEDIA_BYTES,
                 f"File {p} is {size} bytes, over the {GEMINI_MAX_MEDIA_BYTES} byte limit")
        try:
            raw = p.read_bytes()
        except OSError as e:
            raise JevInputError(f"Cannot read file {p}: {e}") from None
    else:
        raise JevInputError(f"File must be a path, bytes or a content block, got {type(item).__name__}")
    _require(raw, f"File {label} is empty")
    sniffed = _sniff_media(raw)
    if kind_mime is None:
        if sniffed is None:
            raise JevInputError("Bytes must be a PDF, PNG, JPEG, WebP or GIF; "
                                "pass other media as a file path")
        kind_mime = sniffed
    elif kind_mime[0] == "document":
        _require(sniffed == kind_mime, f"{label} is not a PDF")
    elif kind_mime[0] == "image" and sniffed:
        _require(sniffed[0] == "image", f"{label} is not an image")
        kind_mime = sniffed   # the signature, not the name: the API refuses a mismatched type
    return {"type": kind_mime[0], "data": base64.b64encode(raw).decode("ascii"),
            "mime_type": kind_mime[1]}


def _gemini_payload(state, questions: dict, model: str, images, files) -> dict:
    """The Decisions API body: `input` (text, then media blocks) instead of `state`."""
    media: list = []
    if images is not None:
        _require(isinstance(images, (list, tuple)) and images, "Provide at least one image")
        for img in images:
            fmt, b64, _ = encode_image(img)
            media.append({"type": "image", "data": b64, "mime_type": f"image/{fmt}"})
    if files is not None:
        _require(isinstance(files, (list, tuple)) and files, "Provide at least one file")
        media.extend(_gemini_media(f) for f in files)
    text = "" if state is None else _gemini_text(state)
    if not media:
        _require(text.strip(), "Gemini refuses an empty input: give a state, images or files")
        inp: str | list = text
    elif text.strip():
        # the API joins adjacent text blocks with no separator
        inp = [{"type": "text", "text": text + ("\n" if media[0].get("type") == "text" else "")},
               *media]
    else:
        inp = media
    return {"model": model, "input": inp,
            "questions": {k: _gemini_question(q) for k, q in questions.items()}}


def _gemini_out(out, model: str) -> None:
    """Bring a Gemini body to the shape the client reads: a blocked input is its own error, usage
    gains input_tokens / output_tokens, and the requested model is named (Gemini does not echo it)."""
    if not isinstance(out, dict):
        return
    fb = out.get("prompt_feedback")
    if isinstance(fb, dict) and fb.get("block_reason"):
        note = str(fb.get("block_reason_message") or "")
        raise JevError(f"blocked by the Gemini input policy: {str(fb['block_reason'])[:40]}"
                       + (f" — {note[:ERROR_BODY_CHARS]}" if note else ""))
    usage = out.get("usage")
    if isinstance(usage, dict):
        usage.setdefault("input_tokens", usage.get("total_input_tokens"))
        usage.setdefault("output_tokens", usage.get("total_output_tokens"))
    out.setdefault("model", model)


def check_answers(out, questions: dict) -> dict:
    """Validate the response body against the questions; fills a missing Score legend."""
    answers = out.get("answers") if isinstance(out, dict) else None
    if not isinstance(answers, dict):
        raise JevError("malformed response: no answers object")
    if set(answers) != set(questions):
        raise JevError(f"malformed response: answered {sorted(answers)}, "
                       f"asked {sorted(questions)}")
    for name, q in questions.items():
        a, kind = answers[name], q["type"]
        if not isinstance(a, dict) or a.get("type", kind) != kind:
            raise JevError(f"malformed response: answer {name!r} is not a {kind}")
        if kind == "noul":
            if not _prob(a.get("noul")):
                raise JevError(f"malformed response: noul of {name!r} is not in [0, 1]")
            continue
        if kind == "box":
            b = a.get("box")
            edges = ("top", "bottom", "left", "right")
            if not (isinstance(b, dict) and set(b) == set(edges)
                    and all(_prob(b[e]) for e in edges)
                    and b["left"] < b["right"] and b["top"] < b["bottom"]):
                raise JevError(f"malformed response: box of {name!r}")
            if not _prob(a.get("confidence")):
                raise JevError(f"malformed response: confidence of {name!r}")
            continue
        if kind == "choice":
            labels = set(q["criteria"])
        else:
            labels = {str(i) for i in range(len(q["criteria"]))}
        probs = a.get("probabilities")
        if not (isinstance(probs, dict) and probs and set(probs) <= labels
                and all(_prob(v) for v in probs.values())):
            raise JevError(f"malformed response: probabilities of {name!r}")
        tolerance = max(PROB_SUM_TOLERANCE, PROB_ROUNDING_PER_LABEL * len(labels))
        if abs(sum(probs.values()) - 1) > tolerance:
            raise JevError(f"malformed response: probabilities of {name!r} sum to "
                           f"{sum(probs.values()):.3f}")
        if not _prob(a.get("confidence")):
            raise JevError(f"malformed response: confidence of {name!r}")
        if kind == "choice":
            picked = a.get("choice")
            if not isinstance(picked, str) or picked not in labels:
                raise JevError(f"malformed response: choice of {name!r} is not an option")
        else:
            if not _prob(a.get("score"), len(labels) - 1):
                raise JevError(f"malformed response: score of {name!r} is out of range")
            if not isinstance(a.get("legend"), dict):
                a["legend"] = {str(i): lvl for i, lvl in enumerate(q["criteria"])}
    return out


# --- transport --------------------------------------------------------------

class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the Authorization header to another host; refuse it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def _error_text(e: urllib.error.HTTPError, key: str) -> str:
    try:
        text = e.read(4096).decode("utf-8", "replace")
    except Exception:
        text = ""
    finally:
        e.close()
    return (text.replace(key, "***") if key else text).strip() or (e.reason or "")


def system_one(state, questions: dict, model: str | None = None,
               timeout: float = 30, retries: int = 1, *, route: str | None = None,
               images: list | None = None, files: list | None = None) -> dict:
    """One call. Returns the API body plus `_seconds`, `_cost_usd`, `_route`.

    Retries only 429/529 (gemini: 429/503), at most `retries` times and 5 s of waiting in
    total: a timed-out or failed request may already have been billed.
    `files` (route gemini only): PDF, image, audio or video paths, bytes, or ready input blocks.
    """
    name, explicit = _route_name(route)
    validate_questions(questions, name)
    url, _, default_model = ROUTES[name]
    gemini = _is_gemini(url)
    chosen_model = model or os.environ.get("JEV_MODEL") or default_model
    if "openrouter.ai" in url:
        chosen_model = OPENROUTER_MODEL_ALIASES.get(chosen_model, chosen_model)
    if gemini:
        payload = _gemini_payload(state, questions, chosen_model, images, files)
        req_limit = (GEMINI_MAX_MEDIA_BYTES if images is not None or files is not None
                     else GEMINI_MAX_TEXT_BYTES)
    else:
        _require(files is None, "files= (PDF, audio, video) work on route gemini only; "
                                "images go in images=")
        payload = {"state": state, "model": chosen_model, "questions": questions}
        if images is not None:
            _attach_images(payload, images, url)
        req_limit = MAX_IMAGE_BYTES if (images is not None or "assets" in payload) else MAX_BYTES
    try:
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as e:
        raise JevInputError(f"state and questions must be finite JSON: {e}") from None
    _require(len(body) <= req_limit, f"request is {len(body)} bytes, over the {req_limit} "
                                     "byte limit — shorten the state or shortlist the options")
    key = _route_key(name, explicit)
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }
    if gemini:
        headers["x-goog-api-key"] = key   # a header, not ?key=: URLs end up in logs
    else:
        headers["Authorization"] = f"Bearer {key}"
    has_box = any(q.get("type") == "box" for q in questions.values())
    if "api.typesafe.ai" in url and (images is not None or has_box or "assets" in payload):
        headers["TypeSafe-Danger-Zone-Images"] = "true"
    retry_on = GEMINI_RETRY_STATUSES if gemini else RETRY_STATUSES
    resp_limit = GEMINI_MAX_RESPONSE_BYTES if gemini else MAX_BYTES
    opener, budget, delay = _opener(), RETRY_BUDGET_S, 1.0
    for attempt in range(max(0, retries) + 1):
        req = urllib.request.Request(url, data=body, method="POST", headers=dict(headers))
        t0 = time.perf_counter()
        try:
            with opener.open(req, timeout=timeout) as r:
                raw = r.read(resp_limit + 1)
            break
        except urllib.error.HTTPError as e:
            text = _error_text(e, key)
            if e.code in retry_on and attempt < retries and budget > 0:
                try:
                    wait = float((e.headers or {}).get("retry-after") or delay)
                except (TypeError, ValueError):
                    wait = delay
                if not math.isfinite(wait):  # "Retry-After: nan" would make time.sleep raise
                    wait = delay
                wait = min(max(wait, 0.0), budget)
                time.sleep(wait)
                budget -= wait
                delay *= 2
                continue
            raise JevError(e.code, text) from None
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:
            reason = getattr(e, "reason", e)
            raise JevError(f"network ({name}): {type(e).__name__}: {reason}") from None
    if len(raw) > resp_limit:
        raise JevError(f"response over the {resp_limit} byte limit")
    try:
        out = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise JevError(f"malformed response: not JSON ({raw[:80]!r})") from None
    if gemini:
        _gemini_out(out, chosen_model)
    check_answers(out, questions)
    usage = out.get("usage") if isinstance(out.get("usage"), dict) else {}
    price = GEMINI_PRICE_PER_TOKEN if gemini else PRICE_PER_TOKEN
    out["_seconds"] = round(time.perf_counter() - t0, 3)
    out["_cost_usd"] = usage.get("cost", (usage.get("input_tokens") or 0) * price)
    out["_route"] = name
    return out


# --- one-liners -------------------------------------------------------------

def _media_kw(route, images, files) -> dict:
    kw: dict = {"route": route}
    if images is not None:
        kw["images"] = images
    if files is not None:
        kw["files"] = files
    return kw


def ask(question: str, state, yes: str | None = None, no: str | None = None, *,
        route: str | None = None, images: list | None = None,
        files: list | None = None) -> float:
    """Probability that the answer is yes."""
    kw = _media_kw(route, images, files)
    return system_one(state, {"q": noul(question, yes, no)}, **kw)["answers"]["q"]["noul"]


def pick(question: str, options, state, *, route: str | None = None,
         images: list | None = None, files: list | None = None) -> tuple[str, dict, float]:
    kw = _media_kw(route, images, files)
    a = system_one(state, {"q": choice(question, options)}, **kw)["answers"]["q"]
    return a["choice"], a["probabilities"], a["confidence"]


def locate(target: str, state, *, route: str | None = None,
           images: list | None = None) -> tuple[dict, float]:
    """Bounding box ({top, bottom, left, right} in [0, 1], confidence) for `target` in an image."""
    kw: dict = {"route": route}
    if images is not None:
        kw["images"] = images
    a = system_one(state, {"q": box(target)}, **kw)["answers"]["q"]
    return a["box"], a["confidence"]


def rank(query: str, candidates: dict, instructions: str | None = None,
         state_extra: dict | None = None, *, route: str | None = None) -> list[tuple[str, float]]:
    """Order candidates {name: description} by how well each answers `query`.

    Uses one Choice per chunk of ≤255 options; with several chunks the winners of each
    are ranked again in a final round, so the probabilities stay comparable. Gemini takes
    no 1-option Choice: a single candidate is returned with 1.0 and no call (a closed-world
    Choice of one option says the same), a 1-option last chunk borrows one from the chunk before.
    """
    _require(isinstance(candidates, dict) and candidates, "rank() needs candidates")
    route_name = _route_name(route)[0]
    gemini = _is_gemini(ROUTES[route_name][0])
    instr = instructions or ("Which of these options best answers the request? "
                             "Read what each option describes, not just its name.")
    state = {"request": query, **(state_extra or {})}
    names = list(candidates)
    chunks = [names[i:i + MAX_CHOICE_OPTIONS] for i in range(0, len(names), MAX_CHOICE_OPTIONS)]
    if gemini and len(chunks) > 1 and len(chunks[-1]) == 1:
        chunks[-2], chunks[-1] = chunks[-2][:-1], chunks[-2][-1:] + chunks[-1]
    # Build and check every chunk's question first so a bad label fails before the first paid call.
    qs = [choice(instr, {n: candidates[n] for n in chunk}) for chunk in chunks]
    if gemini and len(names) == 1:
        _gemini_label(names[0], "q")   # the label rules hold even without a call
        return [(names[0], 1.0)]
    for q in qs:
        validate_questions({"q": q}, route_name)

    def one(q):
        a = system_one(state, {"q": q}, route=route)
        return sorted(a["answers"]["q"]["probabilities"].items(), key=lambda kv: -kv[1])

    if len(qs) == 1:
        return one(qs[0])
    finalists = [n for q in qs for n, _ in one(q)[:10]][:MAX_CHOICE_OPTIONS]
    return one(choice(instr, {n: candidates[n] for n in finalists}))


# --- CLI --------------------------------------------------------------------

def _read_state(a) -> object:
    if a.state_file:
        text = Path(a.state_file).read_text(encoding="utf-8")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    if a.state == "-":
        return sys.stdin.read()
    if a.state is None:
        if getattr(a, "image", None):
            return "Image evaluation."
        if getattr(a, "files", None):
            return ""   # gemini: the media alone are the input
        raise SystemExit("нужен --state «текст» (или --state - для stdin, --state-file, --image, --file)")
    return a.state


def _meta(out: dict) -> str:
    u = out.get("usage") or {}
    return (f"[{out.get('model')} · {out['_route']} · {out['_seconds']} с · "
            f"{u.get('input_tokens')} ток · ${out['_cost_usd']:.6f}]")


def main() -> int:
    reconf = getattr(sys.stdout, "reconfigure", None)
    if reconf:
        reconf(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    route_help = ("typesafe (по умолчанию, или JEV_ROUTE) | jev-1.14 | gemini (gd1) | d1-ultra | d1 | "
                  "liquid | openrouter — только явно")
    ap.add_argument("--route", choices=list(ROUTES), default=None, help=route_help)
    ap.add_argument("--model", default=None, help="переопределить модель (или JEV_MODEL)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def route_arg(p):
        # SUPPRESS keeps a subcommand from overwriting a --route / --model given before it.
        p.add_argument("--route", choices=list(ROUTES), default=argparse.SUPPRESS,
                       help=route_help)
        p.add_argument("--model", default=argparse.SUPPRESS,
                       help="переопределить модель (или JEV_MODEL)")

    def state_args(p):
        p.add_argument("--state", help="текст состояния, или - для stdin")
        p.add_argument("--state-file", help="файл: JSON (станет объектом) или текст")
        p.add_argument("--image", action="append", help="путь к картинке (можно до 8 раз)")
        p.add_argument("--file", action="append", dest="files",
                       help="только --route gemini: PDF, картинка, аудио или видео (можно несколько раз)")
        p.add_argument("--json", action="store_true", help="сырой ответ API")
        route_arg(p)

    p = sub.add_parser("ask", help="да/нет → вероятность «да» (Noul)")
    p.add_argument("question"); p.add_argument("--yes"); p.add_argument("--no")
    state_args(p)
    p = sub.add_parser("choose", help="один из вариантов (Choice)")
    p.add_argument("question"); p.add_argument("options", nargs="+")
    state_args(p)
    p = sub.add_parser("score", help="уровень по шкале (Score), уровни от низшего к высшему")
    p.add_argument("question"); p.add_argument("levels", nargs="+")
    state_args(p)
    p = sub.add_parser("box", help="координаты объекта на картинке (Box, Jev 1.14)")
    p.add_argument("target")
    state_args(p)
    p = sub.add_parser("rank", help="упорядочить кандидатов {имя: описание} под запрос")
    p.add_argument("query"); p.add_argument("--candidates", required=True)
    p.add_argument("-n", type=int, default=10)
    route_arg(p)
    p = sub.add_parser("raw", help="полное тело запроса из JSON-файла")
    p.add_argument("file")
    route_arg(p)
    p = sub.add_parser("selftest", help="живой вызов: RU и EN, три типа вопросов")
    route_arg(p)

    a = ap.parse_args()
    r, m = a.route, a.model
    kw = _media_kw(r, getattr(a, "image", None), getattr(a, "files", None))
    if m is not None:
        kw["model"] = m
    try:
        if a.cmd == "ask":
            out = system_one(_read_state(a), {"q": noul(a.question, a.yes, a.no)}, **kw)
            if a.json: print(json.dumps(out, ensure_ascii=False, indent=1)); return 0
            print(f"да: {out['answers']['q']['noul']:.3f}   {_meta(out)}")
        elif a.cmd == "choose":
            out = system_one(_read_state(a), {"q": choice(a.question, a.options)}, **kw)
            if a.json: print(json.dumps(out, ensure_ascii=False, indent=1)); return 0
            ans = out["answers"]["q"]
            print(f"выбор: {ans['choice']}   уверенность {ans['confidence']:.2f}   {_meta(out)}")
            for k, v in sorted(ans["probabilities"].items(), key=lambda kv: -kv[1]):
                print(f"  {v:.3f}  {k}")
        elif a.cmd == "score":
            out = system_one(_read_state(a), {"q": score(a.question, a.levels)}, **kw)
            if a.json: print(json.dumps(out, ensure_ascii=False, indent=1)); return 0
            ans = out["answers"]["q"]
            print(f"оценка: {ans['score']:.2f} из 0…{len(a.levels) - 1}   "
                  f"уверенность {ans['confidence']:.2f}   {_meta(out)}")
            for k, v in ans["probabilities"].items():
                print(f"  {v:.3f}  {k}: {ans['legend'].get(k, '')}")
        elif a.cmd == "box":
            out = system_one(_read_state(a), {"q": box(a.target)}, **kw)
            if a.json: print(json.dumps(out, ensure_ascii=False, indent=1)); return 0
            ans = out["answers"]["q"]
            b = ans["box"]
            print(f"рамка: left={b['left']:.3f} top={b['top']:.3f} right={b['right']:.3f} "
                  f"bottom={b['bottom']:.3f}   уверенность {ans['confidence']:.2f}   {_meta(out)}")
        elif a.cmd == "rank":
            cands = json.loads(Path(a.candidates).read_text(encoding="utf-8"))
            for name, prob in rank(a.query, cands, route=r)[:a.n]:
                print(f"  {prob:.3f}  {name}")
        elif a.cmd == "raw":
            req = json.loads(Path(a.file).read_text(encoding="utf-8"))
            _require(isinstance(req, dict) and "questions" in req
                     and ("state" in req or "input" in req),
                     "raw: the request needs questions and state (or input, the Gemini form)")
            raw_kw = {"route": r}
            if req.get("images") is not None:
                raw_kw["images"] = req["images"]
            state = req.get("state")
            if "state" not in req:   # Gemini form: input is text, one block or a list of blocks
                state = req["input"] if isinstance(req["input"], str) else ""
                if not isinstance(req["input"], str):
                    _require(_is_gemini(ROUTES[_route_name(r)[0]][0]),
                             "raw: non-string 'input' blocks are the Gemini Decisions API format — pass --route gemini")
                    raw_kw["files"] = (req["input"] if isinstance(req["input"], list)
                                       else [req["input"]])
            out = system_one(state, req["questions"], m or req.get("model"), **raw_kw)
            print(json.dumps(out, ensure_ascii=False, indent=1))
        elif a.cmd == "selftest":
            for lang, state, q in [
                ("RU", "Помогите! Выплаты не проходят уже третий день.", "Сообщение срочное?"),
                ("EN", "Help! My payouts have been failing for 3 days.", "Is this urgent?"),
            ]:
                out = system_one(state, {
                    "urgent": noul(q),
                    "team": choice("Which team should handle this?",
                                   {"billing": "payments, invoices, refunds",
                                    "technical": "bugs, outages, integrations",
                                    "sales": "pricing, upgrades, new accounts"}),
                    "anger": score("How frustrated is the customer?",
                                   ["calm", "frustrated", "very angry"]),
                }, **kw)
                ans = out["answers"]
                print(f"{lang}: срочно {ans['urgent']['noul']:.2f} · отдел {ans['team']['choice']} "
                      f"({ans['team']['confidence']:.2f}) · злость {ans['anger']['score']:.2f}   "
                      f"{_meta(out)}")
    except JevError as e:
        print(f"ОШИБКА: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
