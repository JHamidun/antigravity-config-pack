#!/usr/bin/env python3
"""
pplx-max.py — Perplexity Max/Pro multi-slot subscription wrapper (updated 2026-11-05).

Uses the 3 active slots in ~/.gemini/antigravity-bridge/perplexity/slots/:
  1. account_slot (Max $200/mo): supports claude55opus, claude55opusthinking, claudefable51, gpt6_astra, gemini4argon
  2. account_slot (Pro $20/mo): supports claude55sonnet, claude55sonnetthinking, gpt6_1_sol, grok47, gemini38flash
  3. account_slot (Pro $20/mo): supports claude55sonnet, claude55sonnetthinking, gpt6_1_sol, grok47, gemini38flash
"""
import os
import sys
import io
import json
import glob
import argparse
from uuid import uuid4
from pathlib import Path
from curl_cffi import requests as creq

if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

SLOTS_DIR = Path(r"~/.gemini/antigravity-bridge\perplexity\slots")
ENDPOINT_SSE_ASK = "https://www.perplexity.ai/rest/sse/perplexity_ask"

MODEL_ALIASES = {
    "claude-5.5-opus": "claude55opus",
    "claude-5.5-opus-thinking": "claude55opusthinking",
    "claude-4.7-opus": "claude55opus",
    "claude-4.7-opus-thinking": "claude55opusthinking",
    "opus": "claude55opus",
    "opus-thinking": "claude55opusthinking",
    "fable": "claudefable51",
    "fable-thinking": "claudefable51thinking",
    "astra": "gpt6_astra",
    "astra-thinking": "gpt6_astra_thinking",
    "gpt-6-astra": "gpt6_astra",
    "sonnet": "claude55sonnet",
    "sonnet-thinking": "claude55sonnetthinking",
    "claude-5.5-sonnet": "claude55sonnet",
    "claude-4.6-sonnet": "claude55sonnet",
    "sol": "gpt6_1_sol",
    "grok": "grok47",
}

MAX_ONLY_MODELS = {
    "claude55opus", "claude55opusthinking",
    "claudefable51", "claudefable51thinking",
    "gpt6_astra", "gpt6_astra_thinking",
    "gemini4argon", "gemini4argonthinking",
}

LOGIN_WALL_MARKERS = (
    "sign up and repeat your request",
    "sign in to continue",
    "please sign in",
    "log in to continue",
    "create a free account to continue",
    "sign up to continue",
)


class SlotAuthError(RuntimeError):
    """Raised when a Perplexity slot returns a login-wall or empty auth-gated response."""


def _detect_login_wall(answer: str) -> str | None:
    raw = (answer or "").strip()
    if not raw:
        return "empty_answer"
    low = raw.lower()
    for marker in LOGIN_WALL_MARKERS:
        if marker in low:
            return f"login_wall ({marker})"
    return None


def load_slots(pin_slot: str = ""):
    slots = []
    for p in sorted(SLOTS_DIR.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if not pin_slot and d.get("disabled"):
                continue
            tier = (d.get("session", {}).get("user", {}) or {}).get("subscription_tier") or (
                "max" if d.get("slot") == "account_slot" else "pro"
            )
            d["_tier"] = tier
            slots.append(d)
        except Exception:
            pass
    # Sort so Max slot ('account_slot') comes first, then by priority
    slots.sort(key=lambda x: (0 if x.get("_tier") == "max" else 1, int(x.get("priority", 9)), str(x.get("slot") or "")))
    if pin_slot:
        slots = [s for s in slots if s.get("slot") == pin_slot]
    return slots


def ask_slot(slot_data: dict, query: str, mode: str, requested_model: str):
    tier = slot_data.get("_tier", "pro")
    cookies = slot_data.get("cookies", {})
    if mode == "auto":
        wire_mode = "concise"
        model_pref = "turbo"
    elif mode == "deep research":
        wire_mode = "copilot"
        model_pref = "pplx_alpha"
    elif mode == "reasoning":
        wire_mode = "copilot"
        default_m = "claude55opusthinking" if tier == "max" else "claude55sonnetthinking"
        model_pref = MODEL_ALIASES.get(requested_model, requested_model) if requested_model else default_m
        if tier != "max" and model_pref in MAX_ONLY_MODELS:
            model_pref = "claude55sonnetthinking"
    else:  # pro
        wire_mode = "copilot"
        default_m = "claude55opus" if tier == "max" else "claude55sonnet"
        model_pref = MODEL_ALIASES.get(requested_model, requested_model) if requested_model else default_m
        if tier != "max" and model_pref in MAX_ONLY_MODELS:
            model_pref = "claude55sonnet"

    payload = {
        "query_str": query,
        "params": {
            "attachments": [],
            "frontend_context_uuid": str(uuid4()),
            "frontend_uuid": str(uuid4()),
            "is_incognito": False,
            "language": "en-US",
            "last_backend_uuid": None,
            "mode": wire_mode,
            "model_preference": model_pref,
            "source": "default",
            "sources": ["web"],
            "version": "2.18",
        },
    }
    headers = {
        "accept": "text/event-stream",
        "content-type": "application/json",
        "origin": "https://www.perplexity.ai",
        "referer": "https://www.perplexity.ai/",
    }
    resp = creq.post(ENDPOINT_SSE_ASK, cookies=cookies, headers=headers, json=payload, impersonate="chrome", timeout=120)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} on slot {slot_data.get('slot')}")

    last_json = None
    for chunk in resp.text.split("\r\n\r\n"):
        if chunk.startswith("event: message\r\ndata: "):
            try:
                last_json = json.loads(chunk[len("event: message\r\ndata: "):])
            except Exception:
                pass
    if not last_json:
        raise RuntimeError(f"Empty SSE stream on slot {slot_data.get('slot')}")

    answer_parts = []
    web_sources = []
    for blk in last_json.get("blocks", []) or []:
        if not isinstance(blk, dict):
            continue
        mb = blk.get("markdown_block")
        if isinstance(mb, dict):
            if mb.get("answer"):
                answer_parts.append(mb["answer"])
            elif isinstance(mb.get("chunks"), list):
                answer_parts.append("".join(str(c) for c in mb["chunks"]))
        wb = blk.get("web_result_block")
        if isinstance(wb, dict) and isinstance(wb.get("web_results"), list):
            web_sources.extend(wb["web_results"])

    answer = "\n\n".join(answer_parts) if answer_parts else (last_json.get("answer") or "")
    wall_reason = _detect_login_wall(answer)
    if wall_reason:
        exp = ((slot_data.get("session") or {}).get("expires")) or "unknown"
        raise SlotAuthError(f"{wall_reason} on slot {slot_data.get('slot')} (session.expires={exp})")
    return {
        "ok": True,
        "slot": slot_data.get("slot"),
        "tier": tier,
        "requested_model": model_pref,
        "user_selected_model": last_json.get("user_selected_model"),
        "display_model": last_json.get("display_model"),
        "answer": answer,
        "sources": [
            {
                "title": (s.get("name") or s.get("title") or "")[:120],
                "url": s.get("url", ""),
                "snippet": s.get("snippet", ""),
            }
            for s in web_sources
            if isinstance(s, dict) and s.get("url")
        ],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="+", help="Search query")
    ap.add_argument("--mode", default="reasoning", choices=["auto", "pro", "reasoning", "deep research"])
    ap.add_argument("--model", default="", help="Override model (default: claude55opusthinking on Max, claude55sonnetthinking on Pro)")
    ap.add_argument("--slot", default="", help="Pin slot (account_slot, account_slot, account_slot)")
    ap.add_argument("--json", action="store_true", help="Output structured JSON")
    args = ap.parse_args()

    query = " ".join(args.query)
    slots = load_slots(args.slot)
    if not slots:
        print("ERROR: No Perplexity slots found", file=sys.stderr)
        sys.exit(1)

    slot_errors = []
    for idx, s in enumerate(slots):
        slot_name = s.get("slot") or "unknown"
        try:
            res = ask_slot(s, query, args.mode, args.model)
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"[slot={res['slot']} ({res['tier']}) | model={res['display_model']}]\n")
                print(res["answer"])
                if res["sources"]:
                    print("\n--- SOURCES ---")
                    seen = set()
                    for i, src in enumerate(res["sources"], 1):
                        if src["url"] in seen:
                            continue
                        seen.add(src["url"])
                        print(f"[{i}] {src['title']}\n    {src['url']}")
            return
        except Exception as e:
            exp = ((s.get("session") or {}).get("expires")) or "unknown"
            slot_errors.append({"slot": slot_name, "error": str(e), "session_expires": exp})
            if idx + 1 < len(slots):
                print(f"[pplx-max] slot={slot_name} failed ({e}); failing over to next slot", file=sys.stderr)
            continue

    err_summary = "; ".join(f"{x['slot']}: {x['error']}" for x in slot_errors)
    if args.json:
        print(json.dumps({
            "ok": False,
            "error": "All Perplexity slots failed",
            "slot_errors": slot_errors,
            "hint": "Refresh __Secure-next-auth.session-token via manual browser login in perplexity/slots/<slot>.json",
        }, ensure_ascii=False, indent=2))
    print(f"ERROR: All Perplexity slots failed: {err_summary}", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
