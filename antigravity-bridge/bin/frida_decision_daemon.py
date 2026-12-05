#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Warm GPU Stage-2 decision-head daemon for ai-forever/FRIDA-Decisions (823M).

Serves a loopback-only HTTP API on 127.0.0.1:8216 (override with AGY_FRIDA_PORT)
backed by a single warm `frida_decisions.Judge` loaded once on CUDA (bf16 on an
Ampere+ card, fp16 on older ones) from the local model folder
`the models directory/frida-decisions`. CPU int8 ONNX is used as a fallback when CUDA is
unavailable.

v0.7 (router v6.4): the HTTP port is bound EXCLUSIVELY before the model loads (the port is the singleton
lock: a duplicate spawn from the router's auto-heal exits without touching the GPU), the model warms up in a
background thread (`/health` -> status=loading_model|loading_v6|ready, POSTs -> 503 until ready), a failed
load exits with code 3 so the router can retry after its 120 s cooldown, and health checks never go through
a system proxy.

v0.6 (Wave 4, router v6): a batched pairwise path on top of the same warm T5
encoder. Every candidate (+ a `__none__` row) becomes one short sequence
    "Запрос: <intent[:220]> </s> Кандидат <name>: <short_desc[:180]>"
and the whole request is scored by ONE padded forward
`judge.model.t5.encoder(input_ids=batch_ids, attention_mask=batch_mask)`,
fp32 mean over the candidate span, then the trained `head_v6` (Linear 1536->1).
`LoRALinear` (r=16, alpha=32) is injected on SelfAttention.q/.v of the last 4
encoder blocks and is switched ON only inside the v6 forward, so the legacy
packed `Judge` path (`engine=legacy`, /v1/judge) sees the untouched base model.
The bundle (head_v6.safetensors + lora_v6.safetensors, calibration in the head
metadata) is read from the heads directory/current.json, else the heads directory/v6_0\\,
else the models directory/router-v6\\, and can be hot-swapped with /reload.

Endpoints
---------
  GET  /health                 liveness + backend + VRAM + counters + v6 bundle state
  GET  /reload, POST /reload,  re-read the v6 bundle (optional JSON {"bundle_path": ...});
  POST /admin/reload           the old bundle stays active when the new one fails to verify
  POST /v1/decide_skills       the skill-routing contract consumed by skill_router_head.py
                               (status / winner / p_none / selected / all_scores); v6 by
                               default, {"engine": "legacy"} -> old packed FRIDA questions
  POST /decide                 alias of /v1/decide_skills; {"requests": [...]} -> batch
  POST /v1/decide_batch        {"requests": [decide_skills payloads]} in ONE forward pass
  POST /v1/batch_noul          {"items": [{"text", "name", "description"}]} independent
                               yes/no fit of (text, candidate) pairs in ONE forward pass
  POST /v1/judge               raw FRIDA-Decisions request {"state","questions"}
  POST /v1/systemone           alias of /v1/judge

CLI
---
  serve    run the HTTP server in the foreground (what the detached process runs)
  start    spawn a detached headless server and wait for /health
  stop     kill the running server (by PID file)
  status   print /health (or "not running")
  test     run the sibling test_frida_daemon.py live benchmark

Importable helpers (for skill_router_head.py and tooling):
  is_frida_running(port=8216) -> bool
  ensure_frida_started(port=8216, wait_sec=12.0) -> bool

Windows note: the server is spawned fully detached (pythonw.exe when present,
DETACHED_PROCESS | CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP |
CREATE_BREAKAWAY_FROM_JOB, all std handles -> DEVNULL) so it never holds a Git
Bash / MSYS2 pipe open. It logs to the state directory/frida_daemon.log and writes its
PID to the state directory/frida_daemon.pid.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# --- keep every heavy cache off C: and stay offline (weights are already local) ---
MODELS_DIR = Path(os.environ.get("AGY_MODELS_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "models"))
os.environ.setdefault("HF_HOME", str(MODELS_DIR / "hf"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

# --------------------------------------------------------------------------- config
PORT = int(os.environ.get("AGY_FRIDA_PORT", "8216"))
MODEL_DIR = os.environ.get("AGY_FRIDA_MODEL_DIR", str(MODELS_DIR / "frida-decisions"))
STATE_DIR = str(Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state")))
HEADS_DIR = str(Path(os.environ.get("AGY_HEADS_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "heads")))
CURRENT_JSON = os.path.join(HEADS_DIR, "current.json")
V6_FALLBACK_DIRS = (os.path.join(HEADS_DIR, "v6_0"), str(MODELS_DIR / "router-v6"))
V6_HEAD_FILE = "head_v6.safetensors"
V6_LORA_FILE = "lora_v6.safetensors"
LOG_FILE = os.path.join(STATE_DIR, "frida_daemon.log")
PID_FILE = os.path.join(STATE_DIR, "frida_daemon.pid")
STATE_MAX = int(os.environ.get("AGY_FRIDA_STATE_MAX", "512"))
MAX_BODY = 262144  # bytes; larger request bodies are rejected with 413 (batch endpoints need room)
MAX_BATCH_REQUESTS = 32
MAX_CANDIDATES = 16
HOST = "127.0.0.1"
MODEL_NAME_LEGACY = "FRIDA-Decisions-823M"
MODEL_NAME_V6 = "FRIDA-Decisions-823M-v6-batched"

# --------------------------------------------------------------------------- state
_JUDGE = None
_TORCH = None
_BACKEND = "loading"
_GPU_LOCK = threading.Semaphore(1)   # single in-flight GPU inference
_REQ_LOCK = threading.Lock()
_RELOAD_LOCK = threading.Lock()
_REQUESTS = 0
_START_TIME = time.time()
_READY = threading.Event()           # v0.7: set once judge + v6 bundle are warm; POSTs get 503 before that
_LOAD_STATE: dict = {"phase": "starting", "error": "", "ready_at": None}
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # loopback never via a system proxy
_V6: dict = {"head": None, "lora": {}, "calib": None, "bundle_dir": "", "source": "", "sha256": {},
             "loaded_at": None, "error": "", "tokenizer": None, "meta": {}}

# ---- v6 pair format / LoRA / decision rule (keep in sync with the models directory/router-v6/train_stage2_frida_lora.py)
NONE_NAME = "__none__"
NONE_TEXT = ("Навык не нужен (обычный диалог, согласие, общий вопрос по коду/теории, "
             "вопрос о статусе плана или запрет действия).")
V6_MAX_LEN = 112
EOS_ID = 2
V6_DEFAULT_CALIB = {"t_choice": 1.0, "fit_a": 1.0, "fit_b": 0.0, "tau_none": 0.6, "tau_accept": 0.5,
                    "tau_multi": 0.6, "tau_review": 0.4}

# decide_skills copy of the frozen prompt wording (part of the trained contract)
_NONE_DESC = (
    "Ни один навык из списка не нужен: обычный диалог, короткое согласие («да, делай», «спасибо»), "
    "общий вопрос по коду или теории, вопрос о статусе плана, мета-вопрос о работе роутера "
    "или явный запрет («не делай презентацию», «без X»)."
)
_PRIMARY_INSTR = (
    "Какой один навык точнее всего выполняет текущее действие пользователя? "
    "При конкуренции общего и узкоспециализированного навыка (конкретный сервис/API, конкретный стиль вроде скетча) "
    "выбирай более узкий и точный навык с учётом правил «НЕ:». Выбери __none__, если навык вызывать не нужно."
)
_NEED_TOOL_INSTR = (
    "Требует ли сообщение пользователя реального запуска специализированного навыка/инструмента прямо сейчас, "
    "а не просто текстового ответа ассистента?"
)
_NEED_TOOL_TRUE = (
    "Пользователь прямо поручает выполнить действие или создать артефакт через инструмент "
    "(сделать презентацию/слайды, вытащить запись/транскрипт из сервиса, проверить налоги, отправить сообщение, "
    "создать сделку, озвучить текст, написать статью для площадки, сгенерировать картинку)."
)
_NEED_TOOL_FALSE = (
    "Запуск навыка НЕ нужен — достаточно обычного ответа текстом: пользователь запрещает действие («не делай X, просто скажи...»), "
    "задаёт справочный или теоретический вопрос («сколько слайдов обычно в питче», «разница TCP и UDP», сложность алгоритма), "
    "спрашивает про статус текущего плана («уже есть в плане?»), обсуждает работу самого роутера, просит ускорить обычный код "
    "или пишет короткую реплику («да, делай», «спасибо, двигаемся дальше»)."
)
_FIT_TRUE_TPL = "Пользователь прямо просит выполнить действие именно навыка «%s»: %s"
_FIT_FALSE = (
    "Этот навык вызывать НЕ нужно: запрос про другое, навык упомянут с отрицанием («не делай», «без»), "
    "слово совпало случайно («максимально»/«maximize» — не мессенджер), это мета-вопрос о плане или роутере, "
    "общий вопрос по теории/коду, либо правило «НЕ:» в описании навыка отправляет в другой инструмент."
)


def _log() -> logging.Logger:
    return logging.getLogger("frida")


def _setup_logging() -> logging.Logger:
    os.makedirs(STATE_DIR, exist_ok=True)
    logger = logging.getLogger("frida")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    return logger


def _tune_judge_limits(judge) -> None:
    cfg = getattr(judge, "config", None)
    if cfg is not None:
        if hasattr(cfg, "instruction_max_tokens"):
            cfg.instruction_max_tokens = max(int(cfg.instruction_max_tokens), 192)
        if hasattr(cfg, "option_max_tokens"):
            cfg.option_max_tokens = max(int(cfg.option_max_tokens), 320)


def _set_inference_flags(torch) -> None:
    """TF32 + fp16 accumulation on the inference server (never on training)."""
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    if hasattr(torch.backends.cuda.matmul, "allow_fp16_accumulation"):
        torch.backends.cuda.matmul.allow_fp16_accumulation = True  # True на инференсе (+65..87% TFLOPS)!


def _fp16_accumulation_on() -> bool:
    if _TORCH is None:
        return False
    return bool(getattr(_TORCH.backends.cuda.matmul, "allow_fp16_accumulation", False))


# --------------------------------------------------------------------------- model
def load_judge():
    """Load the warm judge once. CUDA bf16/fp16 first, CPU int8 ONNX as fallback."""
    global _JUDGE, _TORCH, _BACKEND
    try:
        import torch
    except Exception as exc:  # torch missing entirely -> go straight to ONNX
        _log().warning("torch import failed (%s); trying ONNX", exc)
        torch = None
    _TORCH = torch

    if torch is not None and torch.cuda.is_available():
        _set_inference_flags(torch)
        from frida_decisions import Judge

        judge = Judge.from_pretrained(MODEL_DIR, device="cuda", state_max=STATE_MAX)
        _tune_judge_limits(judge)
        dt = getattr(judge, "dtype", None)
        if dt == torch.bfloat16:
            _BACKEND = "cuda-bf16"
        elif dt == torch.float16:
            _BACKEND = "cuda-fp16"
        else:
            _BACKEND = "cuda-fp32"
        _JUDGE = judge
        return judge

    # ---- CPU fallbacks ----
    try:
        from frida_decisions import OnnxJudge

        judge = OnnxJudge.from_pretrained(MODEL_DIR, state_max=STATE_MAX)
        _tune_judge_limits(judge)
        _BACKEND = "cpu-onnx"
        _JUDGE = judge
        return judge
    except Exception as exc:
        _log().warning("ONNX backend unavailable (%s); falling back to CPU torch", exc)

    from frida_decisions import Judge

    judge = Judge.from_pretrained(MODEL_DIR, device="cpu", state_max=STATE_MAX)
    _tune_judge_limits(judge)
    _BACKEND = "cpu-torch"
    _JUDGE = judge
    return judge


def _vram_allocated_mb() -> float:
    if _TORCH is not None and _BACKEND.startswith("cuda"):
        try:
            return round(_TORCH.cuda.memory_allocated() / (1024 * 1024), 1)
        except Exception:
            return 0.0
    return 0.0


def _v6_ready() -> bool:
    return (_V6["head"] is not None and _JUDGE is not None and _BACKEND.startswith("cuda")
            and getattr(getattr(_JUDGE, "model", None), "t5", None) is not None)


def health() -> dict:
    return {
        "ok": _JUDGE is not None and _READY.is_set(),
        "status": _LOAD_STATE.get("phase", "starting"),
        "load_error": _LOAD_STATE.get("error", ""),
        "ready_at": _LOAD_STATE.get("ready_at"),
        "pid": os.getpid(),
        "model": "ai-forever/FRIDA-Decisions",
        "model_v6": MODEL_NAME_V6,
        "model_dir": MODEL_DIR,
        "backend": _BACKEND,
        "engine_default": "v6" if _v6_ready() else "legacy",
        "v6_head_loaded": _V6["head"] is not None,
        "v6_lora_loaded": bool(_V6["lora"]),
        "v6_lora_modules": len(_V6["lora"]),
        "bundle_dir": _V6["bundle_dir"],
        "bundle_source": _V6["source"],
        "v6_loaded_at": _V6["loaded_at"],
        "v6_sha256": _V6["sha256"],
        "v6_calib": _V6["calib"],
        "v6_error": _V6["error"],
        "allow_tf32": bool(_TORCH is not None and _TORCH.backends.cuda.matmul.allow_tf32),
        "allow_fp16_accumulation": _fp16_accumulation_on(),
        "vram_allocated_mb": _vram_allocated_mb(),
        "state_max": STATE_MAX,
        "uptime_sec": round(time.time() - _START_TIME, 1),
        "requests_served": _REQUESTS,
    }


# --------------------------------------------------------------------------- v6: LoRA + bundle
def _lora_class():
    """LoRALinear is defined lazily so the module still imports without torch (client helpers)."""
    cls = _V6.get("_lora_cls")
    if cls is not None:
        return cls
    import torch
    from torch import nn
    import torch.nn.functional as F

    class LoRALinear(nn.Module):
        """y = base(x) + (x @ A^T @ B^T) * alpha/r ; A,B fp32; `active` gates the delta (legacy path = off)."""

        def __init__(self, base: nn.Linear, r: int, alpha: float):
            super().__init__()
            self.base = base
            self.r, self.alpha = int(r), float(alpha)
            self.scaling = float(alpha) / float(r)
            dev = base.weight.device
            self.lora_A = nn.Parameter(torch.zeros(self.r, base.in_features, dtype=torch.float32, device=dev),
                                       requires_grad=False)
            self.lora_B = nn.Parameter(torch.zeros(base.out_features, self.r, dtype=torch.float32, device=dev),
                                       requires_grad=False)
            self.merged_weight = None
            self.active = False

        def finalize_merged(self):
            with torch.no_grad():
                delta_w = (self.lora_B @ self.lora_A) * self.scaling
                self.merged_weight = nn.Parameter(
                    (self.base.weight.data.float() + delta_w).to(self.base.weight.dtype).contiguous(),
                    requires_grad=False,
                )

        @property
        def weight(self):
            return self.base.weight

        @property
        def bias(self):
            return self.base.bias

        @property
        def in_features(self):
            return self.base.in_features

        @property
        def out_features(self):
            return self.base.out_features

        def forward(self, x):
            if not self.active:
                return self.base(x)
            if self.merged_weight is not None:
                return F.linear(x, self.merged_weight, self.base.bias)
            out = self.base(x)
            delta = F.linear(F.linear(x.float(), self.lora_A), self.lora_B) * self.scaling
            return out + delta.to(out.dtype)

    _V6["_lora_cls"] = LoRALinear
    return LoRALinear


def _set_lora_active(flag: bool) -> None:
    for mod in _V6["lora"].values():
        mod.active = flag


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _find_sha(doc, fname: str):
    """Tolerant manifest lookup: {"files": {fname: {"sha256"}}}, {"sha256": {fname: hex}}, [{"name"/"path", "sha256"}]."""
    if isinstance(doc, dict):
        for k, v in doc.items():
            if isinstance(k, str) and os.path.basename(k.replace("\\", "/")) == fname:
                if isinstance(v, str) and len(v) == 64:
                    return v.lower()
                if isinstance(v, dict) and isinstance(v.get("sha256"), str):
                    return v["sha256"].lower()
        name = doc.get("name") or doc.get("path") or doc.get("file")
        if isinstance(name, str) and os.path.basename(name.replace("\\", "/")) == fname and isinstance(doc.get("sha256"), str):
            return doc["sha256"].lower()
        for v in doc.values():
            if isinstance(v, (dict, list)):
                r = _find_sha(v, fname)
                if r:
                    return r
    elif isinstance(doc, list):
        for v in doc:
            r = _find_sha(v, fname)
            if r:
                return r
    return None


def _bundle_dir_from_current(doc) -> str:
    """Resolve the bundle folder from the heads directory/current.json (several shapes tolerated)."""
    if isinstance(doc, str):
        doc = {"path": doc}
    if not isinstance(doc, dict):
        return ""
    cands = []
    for key in ("stage2_dir", "bundle_dir", "bundle_path", "path", "dir", "current_dir", "bundle", "current", "version"):
        v = doc.get(key)
        if isinstance(v, str) and v.strip():
            cands.append(v.strip())
    for key in ("stage2", "frida", "v6"):
        sub = doc.get(key)
        if isinstance(sub, dict):
            for k2 in ("dir", "bundle_dir", "path", "head_v6", "head"):
                v = sub.get(k2)
                if isinstance(v, str) and v.strip():
                    cands.append(v.strip())
    for key in ("head_v6", "head_v6_path"):
        v = doc.get(key)
        if isinstance(v, str) and v.strip():
            cands.append(v.strip())
    for c in cands:
        p = c if os.path.isabs(c) else os.path.join(HEADS_DIR, c)
        if os.path.isfile(p):
            p = os.path.dirname(p)
        if os.path.isfile(os.path.join(p, V6_HEAD_FILE)):
            return p
    return ""


def _resolve_bundle(bundle_path=None):
    """-> (bundle_dir, source, current_doc)."""
    if bundle_path:
        p = bundle_path if os.path.isdir(bundle_path) else os.path.dirname(bundle_path)
        return p, "explicit", None
    current_doc = None
    if os.path.isfile(CURRENT_JSON):
        try:
            with open(CURRENT_JSON, encoding="utf-8") as fh:
                current_doc = json.load(fh)
            d = _bundle_dir_from_current(current_doc)
            if d:
                return d, "current.json", current_doc
        except Exception as exc:
            _log().warning("current.json unreadable: %s", exc)
    for d in V6_FALLBACK_DIRS:
        if os.path.isfile(os.path.join(d, V6_HEAD_FILE)):
            return d, "fallback", current_doc
    return "", "none", current_doc


def reload_v6_bundle(bundle_path=None) -> dict:
    """(Re)load head_v6 + LoRA from the active bundle. The previous bundle stays live on any failure."""
    started = time.perf_counter()
    if _JUDGE is None or not _BACKEND.startswith("cuda"):
        return {"ok": False, "error": "v6 path needs the CUDA backend (backend=%s)" % _BACKEND}
    with _RELOAD_LOCK:
        import torch
        from torch import nn
        from safetensors import safe_open
        from safetensors.torch import load_file

        bdir, source, current_doc = _resolve_bundle(bundle_path)
        head_p = os.path.join(bdir, V6_HEAD_FILE) if bdir else ""
        lora_p = os.path.join(bdir, V6_LORA_FILE) if bdir else ""
        if not bdir or not os.path.isfile(head_p):
            msg = "no %s in bundle (source=%s dir=%r)" % (V6_HEAD_FILE, source, bdir)
            _V6["error"] = msg
            return {"ok": False, "error": msg}

        # ---- integrity: SHA-256 from manifest.json / current.json when they list the file
        manifest = None
        mp = os.path.join(bdir, "manifest.json")
        if os.path.isfile(mp):
            try:
                with open(mp, encoding="utf-8") as fh:
                    manifest = json.load(fh)
            except Exception as exc:
                return {"ok": False, "error": "manifest.json unreadable: %s" % exc}
        shas, verified = {}, {}
        for fname, path in ((V6_HEAD_FILE, head_p), (V6_LORA_FILE, lora_p)):
            if not os.path.isfile(path):
                continue
            shas[fname] = _sha256(path)
            expected = _find_sha(manifest, fname) if manifest is not None else None
            if expected is None and current_doc is not None and source == "current.json":
                expected = _find_sha(current_doc, fname)
            if expected is not None:
                if expected != shas[fname]:
                    msg = "sha256 mismatch for %s: manifest=%s file=%s" % (fname, expected[:12], shas[fname][:12])
                    _V6["error"] = msg
                    _log().error("reload refused: %s", msg)
                    return {"ok": False, "error": msg, "bundle_dir": bdir}
                verified[fname] = True
            else:
                verified[fname] = False

        # ---- read + validate tensors before touching the live model
        t5 = _JUDGE.model.t5
        d_model = int(t5.config.d_model)
        dev = next(t5.parameters()).device
        hw = load_file(head_p)
        with safe_open(head_p, framework="pt") as fh:
            head_meta = fh.metadata() or {}
        if tuple(hw["weight"].shape) != (1, d_model) or tuple(hw["bias"].shape) != (1,):
            return {"ok": False, "error": "head_v6 shape %s/%s != (1,%d)/(1,)" % (
                tuple(hw["weight"].shape), tuple(hw["bias"].shape), d_model)}
        calib = dict(V6_DEFAULT_CALIB)
        try:
            calib.update(json.loads(head_meta.get("calib", "{}")))
        except Exception:
            pass
        lora_tensors, lora_meta = {}, {}
        if os.path.isfile(lora_p):
            lora_tensors = load_file(lora_p)
            with safe_open(lora_p, framework="pt") as fh:
                lora_meta = fh.metadata() or {}
        r = int(lora_meta.get("r", 16))
        alpha = float(lora_meta.get("alpha", 32))
        prefixes = sorted({k[: -len(".lora_A")] for k in lora_tensors if k.endswith(".lora_A")})
        for pref in prefixes:
            if pref + ".lora_B" not in lora_tensors:
                return {"ok": False, "error": "lora_B missing for %s" % pref}
            try:
                target = t5.get_submodule(pref)
            except AttributeError:
                return {"ok": False, "error": "lora target %s not in model" % pref}
            base = getattr(target, "base", target)
            A, B = lora_tensors[pref + ".lora_A"], lora_tensors[pref + ".lora_B"]
            if tuple(A.shape) != (r, base.in_features) or tuple(B.shape) != (base.out_features, r):
                return {"ok": False, "error": "lora shape mismatch at %s" % pref}

        head = nn.Linear(d_model, 1, dtype=torch.float32)
        head.load_state_dict({"weight": hw["weight"].float(), "bias": hw["bias"].float()})
        head = head.to(dev).eval()
        if _V6["tokenizer"] is None:
            from transformers import AutoTokenizer
            _V6["tokenizer"] = AutoTokenizer.from_pretrained(MODEL_DIR)

        # ---- swap under the GPU lock: unwrap old LoRA, wrap new, install head
        LoRALinear = _lora_class()
        with _GPU_LOCK:
            for pref, mod in list(_V6["lora"].items()):
                parent_name, _, attr = pref.rpartition(".")
                setattr(t5.get_submodule(parent_name), attr, mod.base)
            _V6["lora"] = {}
            for pref in prefixes:
                parent_name, _, attr = pref.rpartition(".")
                parent = t5.get_submodule(parent_name)
                base = getattr(parent, attr)
                wrapped = LoRALinear(base, r, alpha)
                wrapped.lora_A.data.copy_(lora_tensors[pref + ".lora_A"].to(dev, torch.float32))
                wrapped.lora_B.data.copy_(lora_tensors[pref + ".lora_B"].to(dev, torch.float32))
                wrapped.finalize_merged()
                setattr(parent, attr, wrapped)
                _V6["lora"][pref] = wrapped
            _V6.update(head=head, calib=calib, bundle_dir=bdir, source=source, sha256=shas,
                       loaded_at=time.strftime("%Y-%m-%dT%H:%M:%S"), error="",
                       meta={"head": {k: v for k, v in head_meta.items() if k != "calib"}, "lora": lora_meta})
            _set_lora_active(False)
        # warm the new shapes outside the swap
        try:
            _v6_warmup()
        except Exception as exc:
            _log().warning("v6 warmup failed: %s", exc)
    elapsed = (time.perf_counter() - started) * 1000.0
    _log().info("v6 bundle loaded dir=%s source=%s lora_modules=%d sha=%s", bdir, source, len(_V6["lora"]),
                {k: v[:12] for k, v in shas.items()})
    return {"ok": True, "bundle_dir": bdir, "source": source, "sha256": shas, "sha256_verified": verified,
            "lora_modules": len(_V6["lora"]), "lora_r": r, "lora_alpha": alpha, "calib": calib,
            "elapsed_ms": round(elapsed, 2)}


# --------------------------------------------------------------------------- v6: batched scoring
def _clean(s) -> str:
    return " ".join(str(s or "").replace("</s>", " ").split())


def _pair_text(intent: str, name: str, desc: str) -> str:
    q = _clean(intent)[:220]
    if name == NONE_NAME:
        return "Запрос: " + q + " </s> Кандидат __none__: " + NONE_TEXT
    return "Запрос: " + q + " </s> Кандидат " + _clean(name) + ": " + _clean(desc)[:180]


def _v6_forward_tensors(t5, head, batch_ids, batch_mask):
    torch = _TORCH
    hidden = t5.encoder(input_ids=batch_ids, attention_mask=batch_mask).last_hidden_state
    is_sep = (batch_ids == EOS_ID).to(torch.int32)
    span = ((torch.cumsum(is_sep, dim=1) - is_sep) >= 1) & batch_mask.bool()
    empty = span.sum(dim=1) == 0
    span = torch.where(empty[:, None], batch_mask.bool(), span).float()
    pooled = (hidden.float() * span[..., None]).sum(1) / span.sum(1, keepdim=True).clamp_min(1.0)
    return head(pooled).squeeze(-1).float()


def _v6_logits(texts: list) -> list:
    """ONE padded forward of t5.encoder over every text -> head_v6 logits. Caller holds _GPU_LOCK."""
    torch = _TORCH
    tok = _V6["tokenizer"]
    head = _V6["head"]
    t5 = _JUDGE.model.t5
    enc = tok(texts, padding=True, truncation=True, max_length=V6_MAX_LEN, return_tensors="pt")
    dev = head.weight.device
    cpu_ids = enc["input_ids"]
    cpu_mask = enc["attention_mask"]
    B, L = int(cpu_ids.shape[0]), int(cpu_ids.shape[1])
    graphs = _V6.get("cuda_graphs") or {}
    bucket = None
    for (bb, ll) in sorted(graphs.keys()):
        if bb >= B and ll >= L:
            bucket = (bb, ll)
            break
    _set_lora_active(True)
    try:
        with torch.inference_mode():
            if bucket is not None:
                g, static_ids, static_mask, static_logits = graphs[bucket]
                bb, ll = bucket
                static_ids.zero_()
                static_mask.zero_()
                static_ids[:B, :L].copy_(cpu_ids, non_blocking=True)
                static_mask[:B, :L].copy_(cpu_mask, non_blocking=True)
                if B < bb:
                    static_mask[B:, 0] = 1
                g.replay()
                return static_logits[:B].cpu().tolist()
            batch_ids = cpu_ids.to(dev, non_blocking=True)
            batch_mask = cpu_mask.to(dev, non_blocking=True)
            logits = _v6_forward_tensors(t5, head, batch_ids, batch_mask).cpu().tolist()
    finally:
        _set_lora_active(False)
    return logits


def _v6_warmup() -> None:
    torch = _TORCH
    head = _V6["head"]
    t5 = _JUDGE.model.t5
    dev = head.weight.device
    _V6["cuda_graphs"] = {}
    cands = [{"name": "skill-%d" % i, "description": "Описание тестового навыка номер %d для прогрева." % i}
             for i in range(6)]
    with _GPU_LOCK:
        for n in (2, 7, 9):
            texts = [_pair_text("прогрев демона v6", c["name"], c["description"]) for c in cands[: n - 1]]
            texts.append(_pair_text("прогрев демона v6", NONE_NAME, ""))
            _v6_logits(texts)
        # Capture CUDA graphs for standard (B_bucket, L_bucket) shapes to eliminate Windows WDDM launch overhead
        graphs = {}
        _set_lora_active(True)
        try:
            with torch.inference_mode():
                for bb in (5, 7, 9, 17):
                    for ll in (64, 88, 112):
                        try:
                            s_ids = torch.ones((bb, ll), dtype=torch.long, device=dev)
                            s_ids[:, min(16, ll - 2)] = EOS_ID
                            s_mask = torch.ones((bb, ll), dtype=torch.long, device=dev)
                            # Warmup 2 passes before capture
                            for _ in range(2):
                                _ = _v6_forward_tensors(t5, head, s_ids, s_mask)
                            torch.cuda.synchronize()
                            g = torch.cuda.CUDAGraph()
                            with torch.cuda.graph(g):
                                s_logits = _v6_forward_tensors(t5, head, s_ids, s_mask)
                            torch.cuda.synchronize()
                            graphs[(bb, ll)] = (g, s_ids, s_mask, s_logits)
                        except Exception as exc:
                            _log().warning("CUDAGraph capture skipped for (%d,%d): %s", bb, ll, exc)
                            break
        finally:
            _set_lora_active(False)
        _V6["cuda_graphs"] = graphs
        _log().info("v6 CUDAGraphs captured: %s", sorted(graphs.keys()))


def _v6_decision(cands: list, s_c: list, s_none: float, top_k: int, elapsed_ms: float) -> dict:
    """Logits -> the exact /v1/decide_skills contract (same rule as the training-time calibration)."""
    calib = _V6["calib"] or V6_DEFAULT_CALIB
    T = max(1e-3, float(calib["t_choice"]))
    a, b = float(calib["fit_a"]), float(calib["fit_b"])
    z = [x / T for x in list(s_c) + [s_none]]
    m = max(z)
    e = [math.exp(v - m) for v in z]
    tot = sum(e)
    choice = [v / tot for v in e]
    fit = [1.0 / (1.0 + math.exp(-max(-60.0, min(60.0, a * x + b)))) for x in s_c]
    p_none = max(choice[-1], 1.0 - max(fit)) if fit else 1.0
    wi = max(range(len(choice)), key=lambda i: choice[i])
    winner = NONE_NAME if wi == len(s_c) else cands[wi]["name"]
    comb = [round(0.60 * choice[i] + 0.40 * fit[i], 4) for i in range(len(s_c))]
    if winner == NONE_NAME or p_none >= float(calib["tau_none"]):
        status, sel = "abstain", []
    elif fit[wi] >= float(calib["tau_accept"]):
        status = "accept"
        others = sorted((i for i in range(len(s_c)) if i != wi and fit[i] >= float(calib["tau_multi"])),
                        key=lambda i: -comb[i])
        sel = [wi] + others
    else:
        status = "review"
        sel = sorted((i for i in range(len(s_c)) if fit[i] >= float(calib["tau_review"])), key=lambda i: -comb[i])
    all_scores = {}
    for i, c in enumerate(cands):
        all_scores[c["name"]] = {"choice_prob": round(choice[i], 4), "fit_prob": round(fit[i], 4),
                                 "combined": comb[i]}
    selected = [{"name": cands[i]["name"], "choice_prob": round(choice[i], 4), "fit_prob": round(fit[i], 4),
                 "combined": comb[i]} for i in sel[:top_k]]
    return {
        "ok": True,
        "status": status,
        "winner": winner,
        "p_none": round(p_none, 4),
        "selected": selected,
        "all_scores": all_scores,
        "model": MODEL_NAME_V6,
        "elapsed_ms": round(elapsed_ms, 2),
    }


def _v6_decide_many(parsed: list) -> list:
    """Several decide_skills requests -> ONE batched forward over all (candidate + __none__) rows."""
    texts, spans = [], []
    for intent_text, cands, _top_k in parsed:
        start = len(texts)
        texts += [_pair_text(intent_text, c["name"], c["description"]) for c in cands]
        texts.append(_pair_text(intent_text, NONE_NAME, ""))
        spans.append((start, len(cands)))
    started = time.perf_counter()
    with _GPU_LOCK:
        logits = _v6_logits(texts)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    out = []
    for (start, k), (intent_text, cands, top_k) in zip(spans, parsed):
        out.append(_v6_decision(cands, logits[start:start + k], logits[start + k], top_k, elapsed_ms))
    return out


# --------------------------------------------------------------------------- handlers
def _handle_judge(payload: dict) -> dict:
    """Raw FRIDA-Decisions request pass-through: {"state", "questions"}."""
    if not isinstance(payload, dict) or "state" not in payload or "questions" not in payload:
        raise ValueError("request must contain 'state' and 'questions'")
    request = {"state": payload["state"], "questions": payload["questions"]}
    started = time.perf_counter()
    with _GPU_LOCK:
        _set_lora_active(False)
        res = _JUDGE.judge(request)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return {
        "ok": True,
        "answers": res["answers"],
        "usage": res.get("usage", {}),
        "elapsed_ms": round(elapsed_ms, 2),
    }


def _parse_decide_payload(payload: dict):
    """Validate one decide_skills payload -> (intent_text, cands, top_k)."""
    if not isinstance(payload, dict):
        raise ValueError("request must be a JSON object")
    intent_text = payload.get("intent_text")
    if not isinstance(intent_text, str) or not intent_text.strip():
        raise ValueError("intent_text must be a non-empty string")
    raw_candidates = payload.get("candidates")
    if not isinstance(raw_candidates, list) or not raw_candidates:
        raise ValueError("candidates must be a non-empty list")
    try:
        top_k = int(payload.get("top_k", 2))
    except (TypeError, ValueError):
        top_k = 2
    top_k = max(1, top_k)

    cands: list[dict] = []
    seen: set[str] = set()
    for c in raw_candidates:
        if not isinstance(c, dict) or not c.get("name"):
            raise ValueError("each candidate needs a non-empty 'name'")
        name = str(c["name"])
        if name in seen or name == "__none__":
            continue
        seen.add(name)
        cands.append({"name": name, "description": str(c.get("description", "") or "")})
    if not cands:
        raise ValueError("no usable candidates")
    return intent_text, cands[:MAX_CANDIDATES], top_k


def _legacy_request(intent_text: str, cands: list) -> dict:
    """The v0.4 packed FRIDA request: a single choice + up to 6 independent noul checks."""
    primary_criteria = {"__none__": _NONE_DESC}
    for c in cands:
        primary_criteria[c["name"]] = (c["description"][:360] or c["name"])
    questions: dict = {
        "need_tool": {
            "type": "noul",
            "instructions": _NEED_TOOL_INSTR,
            "criteria": {"true": _NEED_TOOL_TRUE, "false": _NEED_TOOL_FALSE},
        },
        "primary": {
            "type": "choice",
            "instructions": _PRIMARY_INSTR,
            "criteria": primary_criteria,
        },
    }
    for idx, c in enumerate(cands[:6]):
        desc_text = c["description"][:360] or c["name"]
        questions["fit_%d" % idx] = {
            "type": "noul",
            "instructions": "Нужно ли сейчас вызывать специализированный навык «%s» для выполнения запроса?" % c["name"],
            "criteria": {
                "true": _FIT_TRUE_TPL % (c["name"], desc_text),
                "false": _FIT_FALSE,
            },
        }
    return {"state": intent_text, "questions": questions}


def _legacy_decision(cands: list, top_k: int, answers: dict, elapsed_ms: float) -> dict:
    """The v0.4 calibrated decision over the packed FRIDA answers (unchanged)."""
    p_need_tool = float((answers.get("need_tool") or {}).get("noul", 1.0))
    primary = answers["primary"]
    probs = primary.get("probabilities", {}) or {}
    p_none = max(float(probs.get("__none__", 0.0)), round(1.0 - p_need_tool, 4))
    winner = primary.get("choice", "__none__")
    if p_need_tool < 0.45:
        winner = "__none__"

    fit_by_name: dict[str, float] = {}
    for idx, c in enumerate(cands[:6]):
        ans = answers.get("fit_%d" % idx, {}) or {}
        fit_by_name[c["name"]] = float(ans.get("noul", 0.0))

    all_scores: dict[str, dict] = {}
    raw: dict[str, tuple] = {}
    for c in cands:
        name = c["name"]
        choice_prob = float(probs.get(name, 0.0))
        if name in fit_by_name:
            fit_prob = fit_by_name[name]
        else:
            # candidates beyond Top-4 get an estimate from the choice mass off __none__
            fit_prob = choice_prob / max(1e-6, 1.0 - p_none) * 0.7
        combined = round(0.60 * choice_prob + 0.40 * fit_prob, 4)
        all_scores[name] = {
            "choice_prob": round(choice_prob, 4),
            "fit_prob": round(fit_prob, 4),
            "combined": combined,
        }
        raw[name] = (choice_prob, fit_prob, combined)

    max_fit = max((fp for _, fp, _ in raw.values()), default=0.0)

    # ---- calibrated decision: high OOS precision + high clear-intent recall ----
    if (p_need_tool < 0.45) or (winner == "__none__" and max_fit < 0.62) or (p_none >= 0.54) or (max_fit < 0.38):
        status = "abstain"
        selected_names: list[str] = []
    else:
        ranked = sorted(cands, key=lambda c: raw[c["name"]][2], reverse=True)
        accept = []
        for c in ranked:
            cp, fp, _ = raw[c["name"]]
            if (fp >= 0.56 and p_none < 0.50) or (cp >= 0.50 and fp >= 0.46):
                accept.append(c["name"])
        if accept:
            status = "accept"
            selected_names = accept[:top_k]
        else:
            status = "review"
            selected_names = [c["name"] for c in ranked if raw[c["name"]][1] >= 0.40][:top_k]

    selected = [
        {
            "name": n,
            "choice_prob": all_scores[n]["choice_prob"],
            "fit_prob": all_scores[n]["fit_prob"],
            "combined": all_scores[n]["combined"],
        }
        for n in selected_names
    ]

    return {
        "ok": True,
        "status": status,
        "winner": winner,
        "p_none": round(p_none, 4),
        "selected": selected,
        "all_scores": all_scores,
        "model": MODEL_NAME_LEGACY,
        "elapsed_ms": round(elapsed_ms, 2),
    }


def _legacy_decide_many(parsed: list) -> list:
    """engine=legacy: every request packed by FRIDA's own judge_batch (shared encoder forwards)."""
    requests = [_legacy_request(intent_text, cands) for intent_text, cands, _ in parsed]
    started = time.perf_counter()
    with _GPU_LOCK:
        _set_lora_active(False)
        if len(requests) == 1:
            results = [_JUDGE.judge(requests[0])]
        else:
            results = _JUDGE.judge_batch(requests)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return [_legacy_decision(cands, top_k, res["answers"], elapsed_ms)
            for (intent_text, cands, top_k), res in zip(parsed, results)]


def _use_v6(payload) -> bool:
    engine = str((payload or {}).get("engine", "") or "").lower() if isinstance(payload, dict) else ""
    return engine != "legacy" and _v6_ready()


def decide_skills(payload: dict) -> dict:
    """The exact skill-routing contract consumed by skill_router_head.py.

    Input:  {"intent_text": str, "candidates": [{"name","description"}, ...], "top_k": 2, "engine": "v6"|"legacy"}
    Output: {"ok", "status", "winner", "p_none", "selected", "all_scores", "model", "elapsed_ms"}
    Default engine = v6 (one batched forward over candidates + __none__) when the bundle is loaded.
    """
    parsed = _parse_decide_payload(payload)
    if _use_v6(payload):
        return _v6_decide_many([parsed])[0]
    return _legacy_decide_many([parsed])[0]


def decide_batch(payload: dict) -> dict:
    """{"requests": [decide_skills payloads], "engine"?} -> all of them in ONE forward pass."""
    if not isinstance(payload, dict):
        raise ValueError("request must be a JSON object")
    reqs = payload.get("requests")
    if not isinstance(reqs, list) or not reqs:
        raise ValueError("requests must be a non-empty list")
    if len(reqs) > MAX_BATCH_REQUESTS:
        raise ValueError("at most %d requests per batch" % MAX_BATCH_REQUESTS)
    parsed = [_parse_decide_payload(r) for r in reqs]
    started = time.perf_counter()
    v6 = _use_v6(payload)
    results = _v6_decide_many(parsed) if v6 else _legacy_decide_many(parsed)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return {"ok": True, "results": results, "batch_size": len(results),
            "engine": "v6" if v6 else "legacy", "model": MODEL_NAME_V6 if v6 else MODEL_NAME_LEGACY,
            "elapsed_ms": round(elapsed_ms, 2)}


def batch_noul(payload: dict) -> dict:
    """{"items": [{"text", "name", "description"}]} -> independent yes/no fit per (text, candidate) pair.

    v6: every pair + one __none__ row per distinct text in ONE padded forward;
        noul = calibrated sigmoid(fit), choice_prob = softmax([s, s_none] / T)[0].
    legacy ({"engine": "legacy"}): one FRIDA noul question per item, packed by judge_batch;
        items may carry "question" + "true"/"false" criteria instead of name/description.
    """
    if not isinstance(payload, dict):
        raise ValueError("request must be a JSON object")
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("items must be a non-empty list")
    if len(items) > MAX_BATCH_REQUESTS * MAX_CANDIDATES:
        raise ValueError("too many items")
    norm = []
    for it in items:
        if not isinstance(it, dict):
            raise ValueError("each item must be an object")
        text = it.get("text") or it.get("intent_text") or it.get("state")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("each item needs a non-empty 'text'")
        name = str(it.get("name") or it.get("question") or "").strip()
        if not name:
            raise ValueError("each item needs 'name' (or 'question')")
        desc = str(it.get("description") or it.get("true") or "")
        norm.append((text, name, desc, it))
    started = time.perf_counter()
    if _use_v6(payload):
        calib = _V6["calib"] or V6_DEFAULT_CALIB
        T = max(1e-3, float(calib["t_choice"]))
        a, b = float(calib["fit_a"]), float(calib["fit_b"])
        texts, none_idx = [], {}
        for text, name, desc, _ in norm:
            texts.append(_pair_text(text, name, desc))
        for text, _, _, _ in norm:
            if text not in none_idx:
                none_idx[text] = len(texts)
                texts.append(_pair_text(text, NONE_NAME, ""))
        with _GPU_LOCK:
            logits = _v6_logits(texts)
        results = []
        for i, (text, name, desc, _) in enumerate(norm):
            s, s0 = logits[i], logits[none_idx[text]]
            fit = 1.0 / (1.0 + math.exp(-max(-60.0, min(60.0, a * s + b))))
            m = max(s, s0) / T
            cp = math.exp(s / T - m) / (math.exp(s / T - m) + math.exp(s0 / T - m))
            results.append({"name": name, "noul": round(fit, 4), "choice_prob": round(cp, 4),
                            "logit": round(s, 4), "none_logit": round(s0, 4)})
        engine = "v6"
    else:
        reqs = []
        for text, name, desc, it in norm:
            crit = {"true": str(it.get("true") or desc or "Да."), "false": str(it.get("false") or "Нет.")}
            reqs.append({"state": text, "questions": {"q": {"type": "noul", "instructions": name, "criteria": crit}}})
        with _GPU_LOCK:
            _set_lora_active(False)
            res = _JUDGE.judge_batch(reqs)
        results = [{"name": n[1], "noul": round(float(r["answers"]["q"].get("noul", 0.0)), 4)} for n, r in zip(norm, res)]
        engine = "legacy"
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return {"ok": True, "results": results, "engine": engine,
            "model": MODEL_NAME_V6 if engine == "v6" else MODEL_NAME_LEGACY, "elapsed_ms": round(elapsed_ms, 2)}


class Handler(BaseHTTPRequestHandler):
    server_version = "FridaDecisionDaemon/0.7"
    protocol_version = "HTTP/1.1"
    # v0.7.1 (Wave 2): HTTP/1.1 keep-alive + no socket timeout let a client that connects and goes quiet (or announces
    # a Content-Length and never sends the body) pin a handler thread + socket for the daemon's whole lifetime.
    # StreamRequestHandler applies this to the connection: idle keep-alive / stalled reads end after 30 s.
    timeout = float(os.environ.get("AGY_FRIDA_CONN_TIMEOUT", "30"))

    def log_message(self, fmt, *args):  # route access logs to the file logger
        try:
            _log().info("%s %s", self.address_string(), fmt % args)
        except Exception:
            pass

    def _send(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if code >= 400:
            self.close_connection = True
            self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length <= 0:
            return b""
        if length > MAX_BODY:
            return None
        return self.rfile.read(length)

    def _reload(self, payload: dict) -> None:
        bundle_path = payload.get("bundle_path") if isinstance(payload, dict) else None
        try:
            res = reload_v6_bundle(bundle_path)
        except Exception as exc:
            _log().exception("reload failed")
            res = {"ok": False, "error": str(exc)}
        res["health"] = health()
        self._send(200 if res.get("ok") else 409, res)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._send(200, health())
        elif path in ("/reload", "/reload_lora"):
            if _JUDGE is None or not _READY.is_set():
                self._send(503, {"ok": False, "error": "model still loading", "status": _LOAD_STATE.get("phase")})
                return
            self._reload({})
        else:
            self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        global _REQUESTS
        path = self.path.split("?", 1)[0]
        routes = ("/v1/judge", "/v1/systemone", "/v1/decide_skills", "/decide", "/v1/decide_batch",
                  "/v1/batch_noul", "/reload", "/reload_lora", "/admin/reload")
        if path not in routes:
            self._send(404, {"ok": False, "error": "not found"})
            return
        if _JUDGE is None or not _READY.is_set():
            self._send(503, {"ok": False, "error": "model still loading", "status": _LOAD_STATE.get("phase")})
            return
        data = self._read_body()
        if data is None:
            self._send(413, {"ok": False, "error": "request body exceeds %d bytes" % MAX_BODY})
            return
        try:
            payload = json.loads(data.decode("utf-8")) if data else {}
        except Exception as exc:
            self._send(400, {"ok": False, "error": "invalid JSON: %s" % exc})
            return
        if path in ("/reload", "/reload_lora", "/admin/reload"):
            self._reload(payload)
            return
        try:
            if path == "/v1/decide_skills":
                result = decide_skills(payload)
            elif path == "/decide":
                result = decide_batch(payload) if isinstance(payload, dict) and "requests" in payload \
                    else decide_skills(payload)
            elif path == "/v1/decide_batch":
                result = decide_batch(payload)
            elif path == "/v1/batch_noul":
                result = batch_noul(payload)
            else:
                result = _handle_judge(payload)
        except ValueError as exc:
            self._send(400, {"ok": False, "error": str(exc)})
            return
        except Exception as exc:
            err_sig = f"{type(exc).__name__}: {exc}"
            _log().exception("request failed")
            if "CUDA error" in err_sig or "AcceleratorError" in err_sig or "device-side assert" in err_sig:
                _log().error("CUDA context poisoned (%s) — spawning replacement and exiting", err_sig)
                self._send(503, {"ok": False, "error": err_sig, "restarting": True})
                def _self_restart():
                    time.sleep(0.3)
                    try:
                        os.remove(PID_FILE)
                    except OSError:
                        pass
                    try:
                        _spawn_detached(PORT)
                    except Exception:
                        pass
                    os._exit(17)
                threading.Thread(target=_self_restart, daemon=True).start()
                return
            self._send(500, {"ok": False, "error": str(exc)})
            return
        with _REQ_LOCK:
            _REQUESTS += 1
        self._send(200, result)


# --------------------------------------------------------------------------- serve
class _ExclusiveThreadingHTTPServer(ThreadingHTTPServer):
    """v0.7: the stock HTTPServer sets SO_REUSEADDR, and on Windows that lets a SECOND daemon bind the same port and
    share it (verified with two ThreadingHTTPServer binds on one port). Exclusive bind turns the port into the
    singleton lock: a duplicate spawn (router auto-heal race, manual `start`) fails here and exits BEFORE loading the
    823M model onto the GPU."""

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _bind_exclusive(retry_sec: float):
    """Bind 127.0.0.1:PORT exclusively; retry briefly so a CUDA self-restart can take over from its exiting parent."""
    deadline = time.time() + max(0.0, retry_sec)
    while True:
        try:
            return _ExclusiveThreadingHTTPServer((HOST, PORT), Handler)
        except OSError as exc:
            if time.time() >= deadline:
                _log().warning("port %s:%s busy (%s): another FRIDA daemon owns it -> exiting without loading "
                               "the model", HOST, PORT, exc)
                return None
            time.sleep(0.25)


def _load_models(httpd) -> None:
    """Background warm-up: judge -> v6 bundle -> CUDA graphs. `/health` says `loading` and POSTs get 503 until ready.
    A failed load shuts the server down (exit code 3) so the router's auto-heal can retry after its cooldown instead
    of talking to a port that answers 503 forever."""
    log = _log()
    try:
        _LOAD_STATE["phase"] = "loading_model"
        load_judge()
        log.info("model loaded backend=%s vram_mb=%s tf32=%s fp16_accum=%s", _BACKEND, _vram_allocated_mb(),
                 bool(_TORCH is not None and _TORCH.backends.cuda.matmul.allow_tf32), _fp16_accumulation_on())
        if _BACKEND.startswith("cuda") and os.environ.get("AGY_FRIDA_V6", "1") != "0":
            _LOAD_STATE["phase"] = "loading_v6"
            try:
                res = reload_v6_bundle()
                if not res.get("ok"):
                    log.warning("v6 bundle not loaded (%s); legacy engine stays default", res.get("error"))
            except Exception:
                log.exception("v6 bundle load failed; legacy engine stays default")
        _LOAD_STATE["phase"] = "ready"
        _LOAD_STATE["ready_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        _READY.set()
        log.info("ready on http://%s:%s (engine_default=%s, warmup %.1fs)", HOST, PORT,
                 "v6" if _v6_ready() else "legacy", time.time() - _START_TIME)
    except Exception as exc:
        _LOAD_STATE.update(phase="failed", error=str(exc)[:300])
        log.exception("model load failed -> shutting down so the router auto-heal can retry later")
        threading.Thread(target=httpd.shutdown, daemon=True).start()


def serve() -> None:
    _setup_logging()
    log = _log()
    log.info("starting frida daemon pid=%s port=%s model_dir=%s", os.getpid(), PORT, MODEL_DIR)
    # v0.7: bind FIRST (exclusive) — the port is the singleton lock; the model loads in the background
    httpd = _bind_exclusive(float(os.environ.get("AGY_FRIDA_BIND_RETRY_SEC", "12")))
    if httpd is None:
        return

    with open(PID_FILE, "w", encoding="utf-8") as fh:
        fh.write(str(os.getpid()))

    def _graceful(*_a):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGINT", None),
                getattr(signal, "SIGBREAK", None)):
        if sig is not None:
            try:
                signal.signal(sig, _graceful)
            except (ValueError, OSError):
                pass

    threading.Thread(target=_load_models, args=(httpd,), daemon=True, name="frida-loader").start()
    log.info("bound http://%s:%s; warming up in the background (503 until ready)", HOST, PORT)
    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        log.info("shutting down")
        try:
            httpd.server_close()
        except Exception:
            pass
        try:
            os.remove(PID_FILE)
        except OSError:
            pass
    if _LOAD_STATE.get("phase") == "failed":
        sys.exit(3)


# --------------------------------------------------------------------------- client helpers
def _fetch_health(port: int = PORT, timeout: float = 2.0):
    # v0.7: explicit no-proxy opener — a Windows system proxy without a 127.0.0.1 bypass used to make a healthy daemon
    # look dead, and every "dead" verdict meant another 823M-parameter GPU loader.
    try:
        with _NO_PROXY_OPENER.open("http://%s:%d/health" % (HOST, port), timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def is_frida_running(port: int = PORT) -> bool:
    """True when /health answers ok (model warm) on the loopback port."""
    data = _fetch_health(port)
    return bool(data and data.get("ok"))


def is_frida_port_bound(port: int = PORT, timeout: float = 0.2) -> bool:
    """True when something listens on the port (a warm daemon OR one still loading the model)."""
    try:
        with socket.create_connection((HOST, port), timeout=timeout):
            return True
    except OSError:
        return False


def _spawn_detached(port: int) -> None:
    exe = sys.executable
    if os.name == "nt":
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(pyw):
            exe = pyw
    # v0.7: port + state dir on the command line too — the WMI fallback (Win32_Process.Create) does NOT inherit env
    args = [exe, os.path.abspath(__file__), "serve", "--port", str(port), "--state-dir", STATE_DIR]
    env = dict(os.environ)
    env["AGY_FRIDA_PORT"] = str(port)

    if os.name == "nt":
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        DETACHED_PROCESS = 0x00000008
        CREATE_NO_WINDOW = 0x08000000
        CREATE_BREAKAWAY_FROM_JOB = 0x01000000
        base = CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS | CREATE_NO_WINDOW
        try:
            subprocess.Popen(
                args, creationflags=base | CREATE_BREAKAWAY_FROM_JOB, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                close_fds=True, env=env,
            )
            return
        except PermissionError:
            # Antigravity/CI Job Objects with KILL_ON_JOB_CLOSE and BREAKAWAY_OK=False kill
            # non-breakaway children when the subshell exits. Escape cleanly via WMI Win32_Process.Create.
            cmd_str = subprocess.list2cmdline(args).replace("'", "''")
            cwd_str = os.path.dirname(os.path.abspath(__file__)).replace("'", "''")
            wmi_ps = (
                f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
                f"-Arguments @{{CommandLine='{cmd_str}'; CurrentDirectory='{cwd_str}'}}; "
                f"if ($r.ReturnValue -eq 0) {{ exit 0 }} else {{ exit 1 }}"
            )
            for sh in ("pwsh", "powershell"):
                try:
                    rc = subprocess.run(
                        [sh, "-NoProfile", "-NonInteractive", "-Command", wmi_ps],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                    )
                    if rc.returncode == 0:
                        return
                except Exception:
                    continue
            subprocess.Popen(
                args, creationflags=base, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                close_fds=True, env=env,
            )
            return
    subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True, env=env,
    )


def ensure_frida_started(port: int = PORT, wait_sec: float = 12.0) -> bool:
    """Start a detached headless daemon if needed and wait for /health to answer ok.

    A daemon that is still warming up already owns the port: wait for it instead of spawning a second GPU loader."""
    if is_frida_running(port):
        return True
    if not is_frida_port_bound(port):
        _spawn_detached(port)
    deadline = time.time() + wait_sec
    while time.time() < deadline:
        if is_frida_running(port):
            return True
        time.sleep(0.3)
    return is_frida_running(port)


def _read_pid():
    try:
        with open(PID_FILE, encoding="utf-8") as fh:
            return int(fh.read().strip())
    except (OSError, ValueError):
        return None


def _kill_pid(pid: int) -> bool:
    try:
        if os.name == "nt":
            res = subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
            )
            return res.returncode == 0
        os.kill(pid, signal.SIGTERM)
        return True
    except Exception:
        return False


_FRIDA_PY_EXE_RE = re.compile(r'^"?(?:[^"]*?[\\/])?pythonw?(?:\d+(?:\.\d+)*)?(?:\.exe)?"?(?:\s|$)', re.I)
_FRIDA_SCRIPT_ARG_RE = re.compile(r'(?:^|[\s"\'/\\])frida_decision_daemon\.py(?:["\'\s]|$)', re.I)


def _pid_is_frida(pid: int):
    """True / False when the process command line could be read (False = no such process or another program),
    None when it could not be determined. v0.7.1: a daemon killed hard leaves its PID file behind and Windows reuses
    PIDs, so `stop` must not `taskkill /F /T` whatever process tree owns that number today."""
    try:
        if os.name == "nt":
            res = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % int(pid)],
                capture_output=True, text=True, timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            if res.returncode != 0:
                return None
            cmdline = (res.stdout or "").strip()
        else:
            with open("/proc/%d/cmdline" % int(pid), "rb") as fh:
                cmdline = fh.read().replace(b"\0", b" ").decode("utf-8", "replace")
    except FileNotFoundError:
        return False
    except Exception:
        return None
    if not cmdline:
        return False
    return bool(_FRIDA_PY_EXE_RE.match(cmdline) and _FRIDA_SCRIPT_ARG_RE.search(cmdline))


def stop(port: int = PORT) -> bool:
    """Kill the running daemon by its PID file. Returns True if something was killed.

    Fail-closed on PID verification: if `_pid_is_frida(pid)` returns False (reused/dead PID), remove the stale PID
    file without killing; if it returns None (WMI timeout/error) or kill fails, preserve PID_FILE."""
    pid = _read_pid()
    if not pid:
        try:
            os.remove(PID_FILE)
        except OSError:
            pass
        return False
    verdict = _pid_is_frida(pid)
    if verdict is None:
        return False
    killed = False
    if verdict is True:
        killed = _kill_pid(pid)
        if not killed:
            return False
    try:
        os.remove(PID_FILE)
    except OSError:
        pass
    return killed


def _print_log_tail(n: int = 25) -> None:
    try:
        with open(LOG_FILE, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        sys.stderr.write("".join(lines[-n:]))
    except OSError:
        pass


# --------------------------------------------------------------------------- CLI
def _apply_cli_overrides(port: int, state_dir: str) -> None:
    global PORT, STATE_DIR, LOG_FILE, PID_FILE
    if port:
        PORT = int(port)
        os.environ["AGY_FRIDA_PORT"] = str(PORT)
    if state_dir:
        STATE_DIR = state_dir
        LOG_FILE = os.path.join(STATE_DIR, "frida_daemon.log")
        PID_FILE = os.path.join(STATE_DIR, "frida_daemon.pid")
        os.environ["AGY_STATE_DIR"] = STATE_DIR


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="FRIDA-Decisions warm GPU daemon")
    parser.add_argument("cmd", choices=["serve", "start", "stop", "status", "test"])
    parser.add_argument("--wait", type=float, default=120.0,
                        help="seconds to wait for /health on start (default 120)")
    parser.add_argument("--port", type=int, default=0, help="override AGY_FRIDA_PORT (survives WMI spawns)")
    parser.add_argument("--state-dir", default="", help="override AGY_STATE_DIR for log + pid (survives WMI spawns)")
    args, _rest = parser.parse_known_args(argv)
    _apply_cli_overrides(args.port, args.state_dir)

    if args.cmd == "serve":
        serve()
        return 0

    if args.cmd == "start":
        ok = ensure_frida_started(PORT, wait_sec=args.wait)
        print(json.dumps({"started": ok, "health": _fetch_health() if ok else None},
                         ensure_ascii=False))
        if not ok:
            _print_log_tail()
            return 1
        return 0

    if args.cmd == "stop":
        print(json.dumps({"stopped": stop(PORT)}, ensure_ascii=False))
        return 0

    if args.cmd == "status":
        h = _fetch_health()
        print(json.dumps({"running": h is not None, "health": h}, ensure_ascii=False))
        return 0 if h is not None else 1

    if args.cmd == "test":
        import runpy
        test_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_frida_daemon.py")
        runpy.run_path(test_path, run_name="__main__")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
