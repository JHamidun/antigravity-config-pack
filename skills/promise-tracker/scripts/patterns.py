"""
Shared extraction patterns for promise detection across all channels.
"""
from __future__ import annotations
import re
from datetime import date, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass

# ---------------------------------------------------------------------------
# Promise patterns (first-person commitments)
# ---------------------------------------------------------------------------

MY_PROMISE_PATTERNS: list[str] = [
    r"я\s+(сделаю|сделаль|сделал бы)",
    r"я\s+(пришлю|пришлешь|отправлю|скину|закину|кинул)",
    r"я\s+(подготовлю|подготовил бы|составлю)",
    r"я\s+(напишу|напишет|напишем)",
    r"я\s+(позвоню|перезвоню|созвонюсь)",
    r"я\s+(проверю|посмотрю|изучу|разберусь|уточню)",
    r"я\s+(передам|перешлю|форвардну)",
    r"я\s+(договорюсь|согласую|обсужу)",
    r"я\s+(оплачу|переведу|выставлю)",
    r"я\s+(подпишу|подпишем|согласую)",
    r"я\s+(добавлю|внесу|поставлю)",
    r"(обещаю|обещал|договорились)\s+.{0,60}",
    r"(берусь|возьму на себя)\s+.{0,60}",
    r"(займусь|займусь этим|займу)\s+.{0,60}",
    r"(will\s+send|will\s+do|will\s+prepare|will\s+share|i'll\s+\w+)",
    r"(let me|let's|i'll\s+get)\s+.{0,50}",
    r"(i\s+will\s+\w+|i\s+can\s+(send|do|check|prepare))",
    r"(sure,?\s+(i'll|i\s+will)\s+\w+)",
]

# ---------------------------------------------------------------------------
# Waiting-for-me patterns (others expecting something from me)
# ---------------------------------------------------------------------------

WAITING_FOR_ME_PATTERNS: list[str] = [
    r"(ждём|ждем)\s+(от\s+)?(автора?|тебя|вас)",
    r"(автор[аь]?|owner)\s+(должен|обещал|когда|пришлёт|сделает)",
    r"(напоминаю|напоминает|reminder)[,:]\s*.{0,100}",
    r"(подскажи(те)?|сообщи(те)?|дай(те)?|пришли(те)?)\s+(мне|нам|когда)\s+.{0,80}",
    r"(возвращаюсь|возвращаемся)\s+(к\s+)?(вопросу|теме|нашему)",
    r"(все еще|всё ещё|до\s+сих\s+пор)\s+(жду|ждем|ждём|ожидаем)",
    r"(когда|до когда)\s+(будет|сделаешь|пришлёшь|пришлешь)\s+.{0,60}",
    r"(waiting\s+for|still\s+waiting|any\s+update|following\s+up)",
    r"(could\s+you\s+please|can\s+you\s+please|please\s+(send|provide|update))",
    r"(bumping|bump|gentle\s+reminder|circling\s+back|checking\s+in)",
    r"(нужно\s+от\s+тебя|нужно\s+от\s+вас)\s+.{0,80}",
    r"(буду\s+ждать|буду\s+ждать\s+(от|тебя|вас))",
]

# ---------------------------------------------------------------------------
# Deadline patterns
# ---------------------------------------------------------------------------

_MONTHS_RU = (
    "январ[яе]|феврал[яе]|март[ае]?|апрел[яе]|ма[йя]|июн[яе]|"
    "июл[яе]|август[ае]?|сентябр[яе]|октябр[яе]|ноябр[яе]|декабр[яе]"
)

DEADLINE_PATTERNS: list[str] = [
    r"\b\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?\b",          # 15.06 / 15/06/2026
    r"\b\d{1,2}\s+(" + _MONTHS_RU + r")\b",              # 15 июня
    r"\b(до|к)\s+\d{1,2}[./]\d{1,2}\b",                  # до 15.06
    r"\b(до|к)\s+(понедельника|вторника|среды|четверга|пятницы|субботы|воскресенья)\b",
    r"\b(до|к)\s+(конца\s+недели|конца\s+месяца|конца\s+дня)\b",
    r"\bдо\s+(пятницы|понедельника|среды|четверга)\b",
    r"\bна\s+(следующей|этой)\s+(неделе|неделе)\b",
    r"\b(завтра|послезавтра|сегодня|в\s+(пятницу|понедельник|среду|четверг))\b",
    r"\b(срочно|asap|горит|hot|urgent|критично|ASAP)\b",
    r"\b(by\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b",
    r"\b(by\s+eod|by\s+cob|by\s+end\s+of\s+(day|week|month))\b",
    r"\b(tomorrow|today|asap|urgent)\b",
    r"\bдедлайн\s*:?\s*.{0,40}",
    r"\b(дедлайн|deadline)\b",
]

# ---------------------------------------------------------------------------
# Follow-up indicators
# ---------------------------------------------------------------------------

FOLLOW_UP_INDICATORS: list[str] = [
    r"(напоминаю|reminder)",
    r"(возвращаюсь|возвращаемся)\s+к",
    r"(bumping|bump\s+this|gentle\s+reminder)",
    r"(following\s+up|follow[\s-]up|circling\s+back|checking\s+in)",
    r"(всё\s+ещё|все\s+еще|до\s+сих\s+пор)\s+(жду|ожидаем|ждём)",
    r"(re:|fwd:).*(re:|fwd:)",     # multiple forward/reply chain
    r"(любой\s+апдейт|any\s+update|update\s+please)",
    r"(пинг|ping)\s*[!?]",
]

# ---------------------------------------------------------------------------
# Noise senders to filter out
# ---------------------------------------------------------------------------

NOISE_SENDERS: list[str] = [
    "noreply", "no-reply", "donotreply", "do-not-reply",
    "newsletter", "notifications", "updates", "mailer",
    "support@", "info@", "hello@", "team@",
    "billing@", "invoice@", "payments@",
    "github.com", "gitlab.com", "jira",
    "confluence", "atlassian",
    "google.com", "googleapis.com",
    "amazon.com", "aws.amazon.com",
    "notion.so", "slack.com",
    "linkedin.com", "twitter.com",
    "calendly.com", "zoom.us",
]

NOISE_SUBJECTS: list[str] = [
    "unsubscribe", "newsletter", "digest", "weekly roundup",
    "promotional", "receipt", "order confirmation", "invoice #",
    "your account", "verify your", "confirm your",
    "password reset", "sign in", "login",
]


# ---------------------------------------------------------------------------
# Extraction functions
# ---------------------------------------------------------------------------

def _compile(patterns: list[str]) -> re.Pattern:
    combined = "|".join(f"(?:{p})" for p in patterns)
    return re.compile(combined, re.IGNORECASE | re.UNICODE)


_re_promise = _compile(MY_PROMISE_PATTERNS)
_re_waiting = _compile(WAITING_FOR_ME_PATTERNS)
_re_deadline = _compile(DEADLINE_PATTERNS)
_re_followup = _compile(FOLLOW_UP_INDICATORS)


def extract_promises(text: str) -> list[str]:
    """Return list of sentences/fragments that contain a promise."""
    if not text:
        return []
    results = []
    for sentence in _split_sentences(text):
        if _re_promise.search(sentence):
            results.append(sentence.strip())
    return results


def extract_deadlines(text: str) -> list[str]:
    """Return list of deadline fragments found in text."""
    if not text:
        return []
    return [m.group(0) for m in _re_deadline.finditer(text)]


def detect_follow_up_pressure(messages: list[dict]) -> int:
    """
    Count follow-up messages in a thread (messages without my reply).
    messages: list of {text, from_me: bool}
    Returns count of follow-up indicators from others.
    """
    count = 0
    for msg in messages:
        if msg.get("from_me"):
            continue
        text = msg.get("text", "")
        if _re_followup.search(text) or _re_waiting.search(text):
            count += 1
    return count


def calculate_priority(item: dict) -> str:
    """
    Calculate priority: critical / high / medium / low.

    item keys:
      - overdue: bool
      - follow_up_count: int
      - deadline_text: str | None
      - days_since_contact: int
      - is_important_contact: bool
    """
    if item.get("overdue") or item.get("follow_up_count", 0) >= 3:
        return "critical"

    deadline = (item.get("deadline_text") or "").lower()
    days = item.get("days_since_contact", 0)
    important = item.get("is_important_contact", False)

    urgent_words = {"срочно", "asap", "горит", "urgent", "критично", "сегодня", "завтра"}
    has_urgent = any(w in deadline for w in urgent_words)

    this_week_words = {"пятниц", "понедельник", "сред", "четверг", "эту неделю",
                       "конца недели", "следующей недели", "friday", "monday", "end of week", "eod", "cob"}
    has_this_week = any(w in deadline for w in this_week_words)

    if has_urgent or (has_this_week and important) or (days >= 5 and important):
        return "high"

    if has_this_week or days >= 7 or item.get("follow_up_count", 0) >= 2:
        return "medium"

    return "low"


def is_noise_sender(email_or_username: str) -> bool:
    """Return True if this sender should be filtered out."""
    val = (email_or_username or "").lower()
    return any(noise in val for noise in NOISE_SENDERS)


def is_noise_subject(subject: str) -> bool:
    """Return True if this subject looks like automated/noise mail."""
    val = (subject or "").lower()
    return any(noise in val for noise in NOISE_SUBJECTS)


def _split_sentences(text: str) -> list[str]:
    """Split text into sentences by common delimiters."""
    parts = re.split(r"(?<=[.!?\n])\s+", text)
    # Also split by newline blocks
    result = []
    for part in parts:
        result.extend(part.split("\n"))
    return [p for p in result if len(p.strip()) > 8]
