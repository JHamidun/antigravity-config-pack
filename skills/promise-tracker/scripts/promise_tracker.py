#!/usr/bin/env python3
"""
promise_tracker.py — Cross-channel communication debt audit.

Collects data from TG drafts, TG folder chats, Gmail inbox/sent,
Google Calendar, and Spark meeting transcripts, then surfaces:
  - What was promised (my commitments)
  - Who is waiting for a reply
  - What is overdue or has follow-up pressure

Usage:
  python promise_tracker.py
  python promise_tracker.py --period 7
  python promise_tracker.py --sources tg,gmail --period 14
  python promise_tracker.py --output audit.md
  python promise_tracker.py --format json
"""
from __future__ import annotations
import sys
import os
import argparse
import asyncio
import json
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any

# Add scripts dir to path so sibling modules resolve
_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

sys.stdout.reconfigure(encoding="utf-8")

TG_CLIENT = os.environ.get("TG_CLIENT_PATH", str(Path.home() / ".gemini" / "antigravity-bridge" / "tools" / "tg_client.py"))
IMPORTANT_CONTACTS = {
    x.strip().lower()
    for x in os.environ.get("VIP_CONTACTS", "").split(",")
    if x.strip()
}

# TG folder names to scan for pending conversations (override via TG_FOLDERS_TO_SCAN env var, comma-separated)
TG_FOLDERS_TO_SCAN = [
    x.strip()
    for x in os.environ.get("TG_FOLDERS_TO_SCAN", "Личные,Работа,Проекты").split(",")
    if x.strip()
]


# ---------------------------------------------------------------------------
# TG collectors
# ---------------------------------------------------------------------------

# tg_client.py takes an exclusive lock on the Telegram session (one process at a time; a second one waits 20 s and then
# stops with exit code 69). The three TG collectors run in parallel threads, so their calls take turns here instead:
# every timeout below then measures the call itself, not the time spent waiting for the others.
_TG_TURN = threading.Lock()


def _run_tg(args: list[str], timeout: int = 30) -> str:
    """Run tg_client.py with given args and return stdout."""
    # --readonly: tg_client refuses every command outside its read-only allowlist, so a prompt injection hidden in a
    # chat cannot turn these reads into a send (all commands used below are in that allowlist)
    cmd = ["python", TG_CLIENT, "--readonly"] + args
    try:
        with _TG_TURN:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        if result.returncode in (69, 75, 76):       # session busy / Telegram asks to wait / unknown TL type
            note = (result.stderr or "").strip().splitlines()
            print(f"[tg] {' '.join(args[:3])}: tg_client exit {result.returncode}: "
                  f"{note[-1][:200] if note else 'no message'}", file=sys.stderr)
        return result.stdout
    except subprocess.TimeoutExpired:
        print(f"[tg] timeout: {' '.join(args[:3])}", file=sys.stderr)
        return ""
    except Exception as e:
        print(f"[tg] error: {e}", file=sys.stderr)
        return ""


def collect_tg_drafts() -> list[dict]:
    """Collect TG drafts — messages started but not sent."""
    print("[tg] fetching drafts...", file=sys.stderr)
    raw = _run_tg(["drafts"])
    items = []
    if not raw.strip():
        return items

    # tg_client drafts outputs lines like: chat_title | draft_text
    for line in raw.strip().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|", 1)
        if len(parts) == 2:
            items.append({
                "source": "tg_drafts",
                "contact": parts[0].strip(),
                "text": parts[1].strip(),
                "date": None,
                "channel": "telegram",
            })
        else:
            items.append({
                "source": "tg_drafts",
                "contact": "",
                "text": line,
                "date": None,
                "channel": "telegram",
            })

    print(f"[tg] drafts: {len(items)} items", file=sys.stderr)
    return items


def collect_tg_folder_chats(period_days: int = 30) -> list[dict]:
    """Scan TG folders for conversations with unread/pending messages."""
    print("[tg] fetching folder chats...", file=sys.stderr)
    items = []

    # Get all folders first
    folders_raw = _run_tg(["folders"])
    folder_ids: list[str] = []

    # Try each known folder name
    for folder_name in TG_FOLDERS_TO_SCAN:
        folder_chats_raw = _run_tg(["folder-chats", folder_name], timeout=45)
        if not folder_chats_raw.strip():
            continue

        # Parse chat list from folder-chats output
        for line in folder_chats_raw.strip().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("Folder"):
                continue
            # Try to get recent messages from this chat (last 5 msgs)
            chat_id = line.split()[0] if line.split() else line
            chat_raw = _run_tg(["read-chat", chat_id, "--limit", "10"], timeout=30)
            if not chat_raw:
                continue

            messages = _parse_tg_messages(chat_raw, chat_id)
            if messages:
                items.extend(messages)

    print(f"[tg] folder chats: {len(items)} messages", file=sys.stderr)
    return items


def _parse_tg_messages(raw: str, chat_name: str) -> list[dict]:
    """Parse tg_client read-chat output into message dicts."""
    results = []
    for line in raw.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        results.append({
            "source": "tg_chat",
            "contact": chat_name,
            "text": line,
            "date": None,
            "channel": "telegram",
            "from_me": False,  # we can't reliably detect this from plain output
        })
    return results


def collect_tg_unread() -> list[dict]:
    """Collect unread messages from TG."""
    print("[tg] fetching unread...", file=sys.stderr)
    raw = _run_tg(["unread"], timeout=30)
    items = []
    for line in (raw or "").strip().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            items.append({
                "source": "tg_unread",
                "contact": "",
                "text": line,
                "date": None,
                "channel": "telegram",
                "from_me": False,
            })
    print(f"[tg] unread: {len(items)} items", file=sys.stderr)
    return items


# ---------------------------------------------------------------------------
# Gmail & Calendar collectors
# ---------------------------------------------------------------------------

def collect_gmail(period_days: int) -> list[dict]:
    """Collect Gmail inbox + sent + awaiting reply."""
    try:
        import gmail_fetch
        inbox = gmail_fetch.fetch_inbox(period_days=period_days)
        sent = gmail_fetch.fetch_sent(period_days=period_days)
        awaiting = gmail_fetch.fetch_threads_awaiting_reply(period_days=period_days)

        results = []
        for msg in inbox:
            results.append({
                "source": "gmail_inbox",
                "contact": msg.get("from", ""),
                "text": msg.get("body_preview", "") or msg.get("snippet", ""),
                "subject": msg.get("subject", ""),
                "date": msg.get("date"),
                "channel": "email",
                "message_id": msg.get("message_id", ""),
                "from_me": False,
            })
        for msg in sent:
            results.append({
                "source": "gmail_sent",
                "contact": msg.get("to", ""),
                "text": msg.get("body_preview", "") or msg.get("snippet", ""),
                "subject": msg.get("subject", ""),
                "date": msg.get("date"),
                "channel": "email",
                "message_id": msg.get("message_id", ""),
                "from_me": True,
            })
        for msg in awaiting:
            results.append({
                "source": "gmail_awaiting",
                "contact": msg.get("to", ""),
                "text": msg.get("body_preview", "") or msg.get("snippet", ""),
                "subject": msg.get("subject", ""),
                "date": msg.get("date"),
                "channel": "email",
                "message_id": msg.get("message_id", ""),
                "from_me": True,
                "awaiting_reply": True,
            })

        print(f"[gmail] total: {len(results)} messages", file=sys.stderr)
        return results
    except Exception as e:
        print(f"[gmail] collect failed: {e}", file=sys.stderr)
        return []


def collect_calendar(period_days: int) -> list[dict]:
    """Collect calendar events with attendees."""
    try:
        import calendar_fetch
        events = calendar_fetch.fetch_events(period_days=period_days)
        results = []
        for ev in events:
            if ev.get("external_attendee_count", 0) == 0:
                continue  # skip solo events
            results.append({
                "source": "calendar",
                "contact": ", ".join(
                    a.get("name") or a.get("email", "")
                    for a in ev.get("external_attendees", [])
                ),
                "text": ev.get("description", "") or "",
                "subject": ev.get("summary", ""),
                "date": ev.get("start"),
                "channel": "calendar",
                "event_id": ev.get("event_id", ""),
                "attendees": ev.get("external_attendees", []),
            })
        print(f"[calendar] {len(results)} relevant events", file=sys.stderr)
        return results
    except Exception as e:
        print(f"[calendar] collect failed: {e}", file=sys.stderr)
        return []


def collect_spark(period_days: int) -> list[dict]:
    """Collect Spark meeting transcripts and action items."""
    try:
        import spark_extract
        matches = spark_extract.deep_search_transcripts(period_days=period_days)
        results = []
        for m in matches:
            results.append({
                "source": "spark_transcript",
                "contact": _extract_participants_from_subject(m.get("subject", "")),
                "text": "; ".join(x["context"] for x in m.get("matches", [])[:5]),
                "subject": m.get("subject", ""),
                "date": m.get("start_date"),
                "channel": "spark",
                "message_pk": m.get("message_pk"),
                "match_count": m.get("match_count", 0),
                "ai_summary_preview": m.get("ai_summary_preview", ""),
            })
        print(f"[spark] {len(results)} meetings with promise keywords", file=sys.stderr)
        return results
    except Exception as e:
        print(f"[spark] collect failed: {e}", file=sys.stderr)
        return []


def _extract_participants_from_subject(subject: str) -> str:
    """Try to extract participant names from meeting subject."""
    if not subject:
        return ""
    # Remove common prefixes
    clean = re.sub(r"^(re:|fwd:|recap|meeting|sync|call|zoom|meet)\s*:?\s*", "", subject, flags=re.IGNORECASE)
    return clean.strip()[:80]


# ---------------------------------------------------------------------------
# Phase 2: Extract promises and waiting signals
# ---------------------------------------------------------------------------

def extract_items_from_messages(messages: list[dict]) -> list[dict]:
    """
    Run pattern matching on each message to find promises and waiting signals.
    Returns enriched items ready for cross-referencing.
    """
    try:
        import patterns
    except ImportError:
        print("[extract] patterns module not found", file=sys.stderr)
        return messages

    enriched = []
    for msg in messages:
        text = msg.get("text", "")
        subject = msg.get("subject", "")
        combined = f"{subject}\n{text}"

        promises = patterns.extract_promises(combined)
        deadlines = patterns.extract_deadlines(combined)
        is_waiting = bool(re.search(
            "|".join(patterns.WAITING_FOR_ME_PATTERNS),
            combined,
            re.IGNORECASE | re.UNICODE,
        ))

        # Only keep messages with signals
        if not promises and not is_waiting and not msg.get("awaiting_reply") and msg["source"] not in ("tg_drafts",):
            # Check if source is inherently a signal (drafts, unread)
            if msg.get("source") not in ("tg_drafts", "tg_unread"):
                continue

        item = dict(msg)
        item["promises"] = promises
        item["deadlines"] = deadlines
        item["is_waiting"] = is_waiting
        item["follow_up_count"] = 0  # will be computed in cross-ref
        enriched.append(item)

    print(f"[extract] {len(enriched)} items with signals (from {len(messages)} total)", file=sys.stderr)
    return enriched


# ---------------------------------------------------------------------------
# Phase 3: Cross-reference by contact
# ---------------------------------------------------------------------------

def _normalize_contact(contact: str) -> str:
    """Normalize a contact identifier for grouping."""
    contact = (contact or "").lower().strip()
    # Strip angle brackets from email
    contact = re.sub(r"<[^>]+>", "", contact).strip()
    # Remove @
    contact = contact.lstrip("@")
    # Take first word if "Name <email>"
    if " " in contact:
        parts = contact.split()
        contact = parts[0]
    return contact[:50]


def cross_reference(items: list[dict]) -> list[dict]:
    """
    Group items by contact and compute aggregate signals.
    Returns list of contact-level debt items.
    """
    try:
        import patterns
        _has_patterns = True
    except ImportError:
        _has_patterns = False

    # Group by normalized contact
    groups: dict[str, list[dict]] = {}
    for item in items:
        contact = _normalize_contact(item.get("contact", "unknown"))
        groups.setdefault(contact, []).append(item)

    debt_items = []
    now_epoch = datetime.now(timezone.utc).timestamp()

    for contact, contact_items in groups.items():
        all_promises: list[str] = []
        all_deadlines: list[str] = []
        channels: set[str] = set()
        sources: set[str] = set()
        latest_date: str | None = None
        has_drafts = False
        has_awaiting = False

        for item in contact_items:
            channels.add(item.get("channel", ""))
            sources.add(item.get("source", ""))
            all_promises.extend(item.get("promises", []))
            all_deadlines.extend(item.get("deadlines", []))
            if item.get("awaiting_reply"):
                has_awaiting = True
            if item.get("source") == "tg_drafts":
                has_drafts = True
            d = item.get("date")
            if d and (not latest_date or d > latest_date):
                latest_date = d

        # Days since last contact
        days_since = 999
        if latest_date:
            try:
                dt = datetime.fromisoformat(latest_date.replace("Z", "+00:00"))
                days_since = int((datetime.now(tz=timezone.utc) - dt).total_seconds() / 86400)
            except Exception:
                pass

        # Count follow-up pressure
        follow_up_count = sum(
            1 for item in contact_items
            if item.get("is_waiting")
        )

        # Overdue detection: explicit deadline that has passed
        overdue = False
        for dl in all_deadlines:
            if any(kw in dl.lower() for kw in ["просрочено", "overdue"]):
                overdue = True
                break
            # Simple: if deadline contains a past date
            date_match = re.search(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{4}))?\b", dl)
            if date_match:
                try:
                    day = int(date_match.group(1))
                    month = int(date_match.group(2))
                    year = int(date_match.group(3)) if date_match.group(3) else datetime.now().year
                    deadline_dt = datetime(year, month, day, tzinfo=timezone.utc)
                    if deadline_dt < datetime.now(tz=timezone.utc):
                        overdue = True
                except Exception:
                    pass

        is_important = (
            contact in IMPORTANT_CONTACTS
            or any(imp in contact for imp in IMPORTANT_CONTACTS)
        )

        priority_input = {
            "overdue": overdue,
            "follow_up_count": follow_up_count,
            "deadline_text": " ".join(all_deadlines[:3]),
            "days_since_contact": days_since,
            "is_important_contact": is_important,
        }
        priority = patterns.calculate_priority(priority_input) if _has_patterns else "medium"

        # Representative text (most meaningful promise or context)
        sample_texts = [item.get("text", "")[:200] for item in contact_items if item.get("text")][:3]

        debt_items.append({
            "contact": contact,
            "priority": priority,
            "channels": sorted(channels - {""}),
            "sources": sorted(sources),
            "promises": list(dict.fromkeys(all_promises))[:5],  # deduplicate
            "deadlines": list(dict.fromkeys(all_deadlines))[:5],
            "follow_up_count": follow_up_count,
            "days_since_contact": days_since,
            "latest_date": latest_date,
            "overdue": overdue,
            "has_draft": has_drafts,
            "awaiting_reply": has_awaiting,
            "is_important": is_important,
            "sample_texts": sample_texts,
            "message_count": len(contact_items),
        })

    # Sort by priority
    priority_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    debt_items.sort(key=lambda x: (priority_order.get(x["priority"], 9), -x.get("follow_up_count", 0)))

    return debt_items


# ---------------------------------------------------------------------------
# Phase 4: Output
# ---------------------------------------------------------------------------

def _draft_response(item: dict) -> str:
    """Generate a draft response hint for an item."""
    contact = item["contact"]
    promises = item.get("promises", [])
    deadlines = item.get("deadlines", [])
    channel = item["channels"][0] if item["channels"] else "?"

    if item.get("has_draft"):
        return f"Уже есть черновик в {channel} — отправить"
    if promises:
        promise_text = promises[0][:100]
        deadline = deadlines[0] if deadlines else "скоро"
        return f'"{promise_text}" — отправить до {deadline}'
    if item.get("awaiting_reply"):
        return f"Ответить на письмо (ждут {item.get('days_since_contact', '?')} дн.)"
    if item.get("follow_up_count", 0) > 0:
        return f"Ответить — {item['follow_up_count']}x follow-up без ответа"
    return "Написать и закрыть коммуникационный долг"


def format_markdown(debt_items: list[dict], period_days: int, sources_used: list[str]) -> str:
    """Format the audit result as markdown."""
    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    lines = [
        f"# Аудит коммуникационного долга",
        f"*{now} | Период: {period_days} дн. | Источники: {', '.join(sources_used)}*",
        "",
    ]

    sections: dict[str, list[dict]] = {
        "critical": [],
        "high": [],
        "medium": [],
        "low": [],
    }
    for item in debt_items:
        sections[item["priority"]].append(item)

    labels = {
        "critical": "КРИТИЧНО (просрочено / 3+ follow-up)",
        "high": "ВЫСОКИЙ (эта неделя / важный контакт)",
        "medium": "СРЕДНИЙ (висит, но терпит)",
        "low": "НИЗКИЙ",
    }
    emojis = {"critical": "🔴", "high": "🟡", "medium": "🔵", "low": "⚪"}

    for level in ["critical", "high", "medium", "low"]:
        items = sections[level]
        if not items:
            continue

        lines.append(f"## {emojis[level]} {labels[level]} ({len(items)})")
        lines.append("")

        for item in items:
            contact = item["contact"]
            channels = " + ".join(item.get("channels", []))
            days = item.get("days_since_contact", "?")
            fu_count = item.get("follow_up_count", 0)
            draft = _draft_response(item)

            lines.append(f"### {contact} | {channels}")

            if item.get("overdue"):
                lines.append(f"  **ПРОСРОЧЕНО**")
            if days != 999:
                lines.append(f"  Последний контакт: {days} дн. назад")
            if fu_count > 0:
                lines.append(f"  Follow-ups без ответа: {fu_count}")

            promises = item.get("promises", [])
            if promises:
                lines.append(f"  Обещано:")
                for p in promises[:3]:
                    lines.append(f"    - {p[:120]}")

            deadlines = item.get("deadlines", [])
            if deadlines:
                lines.append(f"  Дедлайн: {', '.join(deadlines[:3])}")

            if item.get("has_draft"):
                lines.append(f"  ✏️ Есть черновик в TG")

            lines.append(f"  → **{draft}**")
            lines.append("")

    if not any(sections.values()):
        lines.append("*Коммуникационных долгов не найдено.*")

    total = sum(len(v) for v in sections.values())
    lines.append(f"---")
    lines.append(f"*Всего: {total} контактов с долгом*")

    return "\n".join(lines)


def format_json(debt_items: list[dict]) -> str:
    return json.dumps(debt_items, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------

def run_audit(period_days: int = 30, sources: list[str] | None = None) -> list[dict]:
    """
    Run the full 4-phase audit. Returns cross-referenced debt items.
    """
    all_sources = sources or ["tg", "gmail", "calendar", "spark"]
    all_messages: list[dict] = []

    print(f"[promise_tracker] starting audit (period={period_days}d, sources={all_sources})", file=sys.stderr)

    # Phase 1: COLLECT in parallel
    tasks: dict[str, Any] = {}

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures: dict[Any, str] = {}

        if "tg" in all_sources:
            futures[executor.submit(collect_tg_drafts)] = "tg_drafts"
            futures[executor.submit(collect_tg_unread)] = "tg_unread"
            futures[executor.submit(collect_tg_folder_chats, period_days)] = "tg_folders"

        if "gmail" in all_sources:
            futures[executor.submit(collect_gmail, period_days)] = "gmail"

        if "calendar" in all_sources:
            futures[executor.submit(collect_calendar, period_days)] = "calendar"

        if "spark" in all_sources:
            futures[executor.submit(collect_spark, period_days)] = "spark"

        for future in as_completed(futures):
            source_name = futures[future]
            try:
                result = future.result()
                all_messages.extend(result)
                print(f"[collect] {source_name}: {len(result)} items", file=sys.stderr)
            except Exception as e:
                print(f"[collect] {source_name} failed: {e}", file=sys.stderr)

    print(f"[promise_tracker] collected {len(all_messages)} total messages", file=sys.stderr)

    # Phase 2: EXTRACT
    enriched = extract_items_from_messages(all_messages)

    # Phase 3: CROSS-REFERENCE
    debt_items = cross_reference(enriched)

    print(f"[promise_tracker] audit complete: {len(debt_items)} contacts with debt", file=sys.stderr)
    return debt_items


def main() -> None:
    parser = argparse.ArgumentParser(description="Cross-channel communication debt audit")
    parser.add_argument("--period", type=int, default=30, help="Lookback period in days (default: 30)")
    parser.add_argument(
        "--sources",
        default="all",
        help="Comma-separated: tg,gmail,calendar,spark or 'all' (default: all)",
    )
    parser.add_argument("--output", default="-", help="Output file path (default: stdout)")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    parser.add_argument("--min-priority", choices=["critical", "high", "medium", "low"], default="low")
    args = parser.parse_args()

    # Parse sources
    if args.sources == "all":
        sources = ["tg", "gmail", "calendar", "spark"]
    else:
        sources = [s.strip().lower() for s in args.sources.split(",")]

    # Run audit
    debt_items = run_audit(period_days=args.period, sources=sources)

    # Filter by min priority
    priority_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    min_level = priority_order.get(args.min_priority, 3)
    filtered = [i for i in debt_items if priority_order.get(i["priority"], 9) <= min_level]

    # Format output
    if args.format == "json":
        output = format_json(filtered)
    else:
        output = format_markdown(filtered, period_days=args.period, sources_used=sources)

    # Write output
    if args.output == "-":
        print(output)
    else:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(output)
        print(f"[promise_tracker] written to {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
