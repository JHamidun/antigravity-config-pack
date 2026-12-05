"""
Spark Desktop meeting transcript extractor for promise-tracker.
Reads from Spark's local SQLite databases.

DB paths:
  messages.sqlite  — email messages + meetTranscriptEvent table
  cache.sqlite     — messageBodyParsedData, messageBodyHtml
"""
from __future__ import annotations
import sys
import os
import sqlite3
import json
import re
import base64
from datetime import datetime, timedelta, timezone
from typing import Any

sys.stdout.reconfigure(encoding="utf-8")

SPARK_DB_DIR = os.environ.get(
    "SPARK_DB_DIR",
    os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Spark Desktop", "core-data", "databases"),
)
MESSAGES_DB = os.path.join(SPARK_DB_DIR, "messages.sqlite")
CACHE_DB = os.path.join(SPARK_DB_DIR, "cache.sqlite")

# Default keywords for promise detection in transcripts
DEFAULT_KEYWORDS: list[str] = [
    "я сделаю", "я пришлю", "я подготовлю", "я закину", "я отправлю",
    "ждём от", "нужно сделать",
    "до пятницы", "до понедельника", "на следующей неделе",
    "завтра", "срочно", "блокер", "обещал", "обещали",
    "action item", "follow up", "следующий шаг", "следующие шаги",
    "i'll", "i will send", "i will prepare", "need to",
]

try:
    from bs4 import BeautifulSoup
    _BS4_AVAILABLE = True
except ImportError:
    _BS4_AVAILABLE = False


def _open_db(path: str) -> sqlite3.Connection | None:
    if not os.path.exists(path):
        print(f"[spark_extract] DB not found: {path}", file=sys.stderr)
        return None
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn
    except Exception as e:
        print(f"[spark_extract] Cannot open {path}: {e}", file=sys.stderr)
        return None


def _epoch_to_iso(epoch: int | float | None) -> str | None:
    if not epoch:
        return None
    try:
        return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat()
    except Exception:
        return None


def _days_ago_epoch(days: int) -> float:
    return (datetime.now(timezone.utc) - timedelta(days=days)).timestamp()


def _extract_text_from_spark_json(data: bytes) -> str:
    """
    Spark stores message bodies as a custom JSON format with base64-encoded stringData.
    Extract readable text from it.
    """
    try:
        obj = json.loads(data.decode("utf-8", errors="replace"))
        texts = []

        def _walk(node: Any) -> None:
            if isinstance(node, dict):
                # RSMMessageBodyTextPart has attributedText.stringData (base64)
                if node.get("typeName") == "RSMMessageBodyTextPart":
                    val = node.get("value", {})
                    at = val.get("attributedText", {})
                    sd = at.get("stringData", "")
                    if sd:
                        try:
                            decoded = base64.b64decode(sd + "==").decode("utf-8", errors="replace")
                            texts.append(decoded.strip())
                        except Exception:
                            pass
                for v in node.values():
                    _walk(v)
            elif isinstance(node, list):
                for item in node:
                    _walk(item)

        _walk(obj)
        return "\n".join(t for t in texts if t)
    except Exception:
        return ""


def _extract_html_sections(html: str) -> dict[str, str]:
    """
    Extract meeting summary and transcript sections from Spark HTML body.
    Looks for: div[name='meetingSummarySparkSection'] and div[name='meetingTranscriptSparkSection']
    """
    sections: dict[str, str] = {}
    if not html:
        return sections

    if _BS4_AVAILABLE:
        soup = BeautifulSoup(html, "html.parser")
        for section_name in ["meetingSummarySparkSection", "meetingTranscriptSparkSection",
                              "meetingActionItemsSparkSection"]:
            el = soup.find(attrs={"name": section_name})
            if el:
                sections[section_name] = el.get_text(separator="\n").strip()
        # Fallback: full body text
        if not sections:
            sections["body"] = soup.get_text(separator="\n").strip()[:3000]
    else:
        # Regex fallback
        for section_name in ["meetingSummarySparkSection", "meetingTranscriptSparkSection",
                              "meetingActionItemsSparkSection"]:
            pattern = rf'name=["\']?{re.escape(section_name)}["\']?[^>]*>(.*?)</div'
            m = re.search(pattern, html, re.DOTALL | re.IGNORECASE)
            if m:
                # Strip HTML tags
                text = re.sub(r"<[^>]+>", " ", m.group(1))
                sections[section_name] = re.sub(r"\s+", " ", text).strip()[:3000]

    return sections


def list_meetings(period_days: int = 30) -> list[dict]:
    """
    List meeting emails from Spark (those with transcript data).
    Returns list of meeting dicts.
    """
    conn_msgs = _open_db(MESSAGES_DB)
    conn_cache = _open_db(CACHE_DB)

    if not conn_msgs:
        return []

    cutoff = _days_ago_epoch(period_days)
    results = []

    try:
        # meetTranscriptEvent links to messages.messages via messagePk
        rows = conn_msgs.execute("""
            SELECT te.messagePk, te.summary, te.startDate,
                   m.subject, m.messageFrom, m.messageTo,
                   m.creationDate, m.receivedDate, m.pk
            FROM meetTranscriptEvent te
            JOIN messages m ON m.pk = te.messagePk
            WHERE te.startDate >= ?
            ORDER BY te.startDate DESC
        """, (cutoff,)).fetchall()

        for row in rows:
            meeting = {
                "message_pk": row["messagePk"],
                "subject": row["subject"] or "",
                "from": row["messageFrom"] or "",
                "to": row["messageTo"] or "",
                "start_date": _epoch_to_iso(row["startDate"]),
                "created_date": _epoch_to_iso(row["creationDate"]),
                "ai_summary": (row["summary"] or "")[:1000],
                "sections": {},
            }

            # Try to get HTML body from cache
            if conn_cache:
                try:
                    html_row = conn_cache.execute(
                        "SELECT data FROM messageBodyHtml WHERE messagePk = ?",
                        (row["messagePk"],)
                    ).fetchone()
                    if html_row and html_row["data"]:
                        html = html_row["data"]
                        if isinstance(html, bytes):
                            html = html.decode("utf-8", errors="replace")
                        meeting["sections"] = _extract_html_sections(html)
                except Exception as e:
                    print(f"[spark_extract] HTML fetch for pk={row['messagePk']}: {e}", file=sys.stderr)

            results.append(meeting)

    except Exception as e:
        print(f"[spark_extract] list_meetings failed: {e}", file=sys.stderr)
    finally:
        conn_msgs.close()
        if conn_cache:
            conn_cache.close()

    print(f"[spark_extract] found {len(results)} meetings (period={period_days}d)", file=sys.stderr)
    return results


def extract_action_items(message_pk: int) -> list[dict]:
    """
    Extract action items from a specific meeting by messagePk.
    Returns list of {text, assignee, deadline} dicts.
    """
    conn_cache = _open_db(CACHE_DB)
    conn_msgs = _open_db(MESSAGES_DB)

    action_items = []

    if conn_cache:
        try:
            html_row = conn_cache.execute(
                "SELECT data FROM messageBodyHtml WHERE messagePk = ?",
                (message_pk,)
            ).fetchone()
            if html_row and html_row["data"]:
                html = html_row["data"]
                if isinstance(html, bytes):
                    html = html.decode("utf-8", errors="replace")
                sections = _extract_html_sections(html)
                action_section = sections.get("meetingActionItemsSparkSection", "")
                summary_section = sections.get("meetingSummarySparkSection", "")

                # Parse action items from text
                combined = action_section + "\n" + summary_section
                for line in combined.split("\n"):
                    line = line.strip()
                    if not line or len(line) < 10:
                        continue
                    # Look for action item markers
                    if re.search(r"(action|task|todo|нужно|сделать|подготовить|отправить|написать|✓|•|-\s)", line, re.IGNORECASE):
                        action_items.append({
                            "text": line[:300],
                            "assignee": _extract_assignee(line),
                            "deadline": _extract_deadline_from_line(line),
                            "message_pk": message_pk,
                        })
        except Exception as e:
            print(f"[spark_extract] extract_action_items pk={message_pk}: {e}", file=sys.stderr)
        finally:
            conn_cache.close()

    if conn_msgs:
        conn_msgs.close()

    return action_items


def deep_search_transcripts(
    period_days: int = 30,
    keywords: list[str] | None = None,
) -> list[dict]:
    """
    Deep search through all meeting transcripts for promise/action keywords.
    Returns list of {meeting_subject, start_date, matched_text, keyword, message_pk}.
    """
    search_keywords = keywords or DEFAULT_KEYWORDS
    meetings = list_meetings(period_days)
    results = []

    for meeting in meetings:
        subject = meeting.get("subject", "")
        start_date = meeting.get("start_date", "")
        ai_summary = meeting.get("ai_summary", "")
        sections = meeting.get("sections", {})
        msg_pk = meeting.get("message_pk")

        # Combine all text sources
        full_text = ai_summary + "\n"
        for section_text in sections.values():
            full_text += section_text + "\n"

        # Search for keywords
        matched: list[dict] = []
        for kw in search_keywords:
            if kw.lower() in full_text.lower():
                # Extract surrounding context
                idx = full_text.lower().find(kw.lower())
                start = max(0, idx - 80)
                end = min(len(full_text), idx + 200)
                context = full_text[start:end].strip()
                matched.append({"keyword": kw, "context": context})

        if matched:
            results.append({
                "message_pk": msg_pk,
                "subject": subject,
                "start_date": start_date,
                "from": meeting.get("from", ""),
                "matches": matched,
                "match_count": len(matched),
                "ai_summary_preview": ai_summary[:300],
            })

    print(f"[spark_extract] deep_search: {len(results)} meetings with matches", file=sys.stderr)
    return sorted(results, key=lambda x: x.get("start_date") or "", reverse=True)


def _extract_assignee(text: str) -> str | None:
    """Try to extract who is responsible from an action item line."""
    # Patterns like "@Author", "Автор:", "Assigned to: X"
    patterns = [
        r"@(\w+)",
        r"(автор|owner)\b",
        r"assigned\s+to[:\s]+(\w+)",
        r"ответственный[:\s]+(\w+)",
    ]
    for p in patterns:
        m = re.search(p, text, re.IGNORECASE)
        if m:
            return m.group(1) if m.lastindex else m.group(0)
    return None


def _extract_deadline_from_line(text: str) -> str | None:
    """Extract deadline hint from an action item line."""
    patterns = [
        r"\b\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?\b",
        r"до\s+(пятницы|понедельника|среды|четверга|завтра|конца\s+недели)",
        r"by\s+(monday|tuesday|wednesday|thursday|friday|tomorrow|eod|cob)",
    ]
    for p in patterns:
        m = re.search(p, text, re.IGNORECASE)
        if m:
            return m.group(0)
    return None


if __name__ == "__main__":
    meetings = list_meetings(period_days=14)
    print(json.dumps(meetings[:3], ensure_ascii=False, indent=2))
    print(f"\nTotal: {len(meetings)} meetings")
