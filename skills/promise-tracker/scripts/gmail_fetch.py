"""
Gmail fetcher for promise-tracker.
Uses OAuth token from ~/.claude/google_oauth_token.json.
"""
from __future__ import annotations
import sys
import os
import json
import base64
import re
from datetime import datetime, timedelta, timezone
from typing import Any

sys.stdout.reconfigure(encoding="utf-8")

OAUTH_TOKEN_PATH = os.environ.get(
    "GOOGLE_OAUTH_TOKEN_PATH",
    os.path.expanduser("~/.gemini/google_oauth_token.json"),
)

# Import guard — fail gracefully if google libs not installed
try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    _GOOGLE_AVAILABLE = True
except ImportError:
    _GOOGLE_AVAILABLE = False


def _get_credentials() -> Any:
    if not _GOOGLE_AVAILABLE:
        raise RuntimeError("google-auth and google-api-python-client are required: pip install google-auth google-auth-oauthlib google-api-python-client")
    with open(OAUTH_TOKEN_PATH) as f:
        token_data = json.load(f)
    creds = Credentials.from_authorized_user_info(token_data)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        # Persist refreshed token
        with open(OAUTH_TOKEN_PATH, "w") as f:
            json.dump(json.loads(creds.to_json()), f, indent=2)
    return creds


def _build_service() -> Any:
    creds = _get_credentials()
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _epoch_from_days_ago(days: int) -> int:
    dt = datetime.now(timezone.utc) - timedelta(days=days)
    return int(dt.timestamp())


def _parse_header(headers: list[dict], name: str) -> str:
    for h in headers:
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def _decode_body(payload: dict) -> str:
    """Extract plain text or HTML body from Gmail payload."""
    mime = payload.get("mimeType", "")
    body_data = payload.get("body", {}).get("data", "")

    if body_data and "text" in mime:
        try:
            return base64.urlsafe_b64decode(body_data + "==").decode("utf-8", errors="replace")
        except Exception:
            return ""

    parts = payload.get("parts", [])
    for part in parts:
        text = _decode_body(part)
        if text:
            return text
    return ""


def _clean_body(raw: str, max_chars: int = 1000) -> str:
    """Strip HTML tags and collapse whitespace."""
    text = re.sub(r"<[^>]+>", " ", raw)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]


def _is_noise(from_addr: str, subject: str) -> bool:
    from patterns import is_noise_sender, is_noise_subject
    return is_noise_sender(from_addr) or is_noise_subject(subject)


def _fetch_messages(service: Any, query: str, max_results: int = 100) -> list[dict]:
    """Fetch message metadata + snippets matching a query."""
    results = []
    page_token = None

    while True:
        kwargs: dict[str, Any] = {"userId": "me", "q": query, "maxResults": min(max_results - len(results), 100)}
        if page_token:
            kwargs["pageToken"] = page_token
        resp = service.users().messages().list(**kwargs).execute()
        messages = resp.get("messages", [])
        results.extend(messages)
        page_token = resp.get("nextPageToken")
        if not page_token or len(results) >= max_results:
            break

    return results


def _get_message_detail(service: Any, msg_id: str) -> dict:
    return service.users().messages().get(
        userId="me",
        id=msg_id,
        format="full",
        metadataHeaders=["From", "To", "Subject", "Date"],
    ).execute()


def _msg_to_dict(msg: dict, direction: str) -> dict:
    payload = msg.get("payload", {})
    headers = payload.get("headers", [])
    subject = _parse_header(headers, "Subject")
    from_addr = _parse_header(headers, "From")
    to_addr = _parse_header(headers, "To")
    date_str = _parse_header(headers, "Date")
    snippet = msg.get("snippet", "")
    body = _clean_body(_decode_body(payload))

    # Parse date
    epoch_ms = int(msg.get("internalDate", 0))
    dt = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)

    return {
        "message_id": msg.get("id", ""),
        "thread_id": msg.get("threadId", ""),
        "direction": direction,
        "date": dt.isoformat(),
        "date_epoch": epoch_ms // 1000,
        "from": from_addr,
        "to": to_addr,
        "subject": subject,
        "snippet": snippet,
        "body_preview": body[:600] if body else snippet[:600],
    }


def fetch_inbox(period_days: int = 30, filter_noise: bool = True, max_results: int = 200) -> list[dict]:
    """
    Fetch inbox messages from the last `period_days` days.
    Returns list of message dicts.
    """
    if not _GOOGLE_AVAILABLE:
        print("[gmail_fetch] google libs not available, skipping", file=sys.stderr)
        return []

    try:
        service = _build_service()
        epoch = _epoch_from_days_ago(period_days)
        query = f"in:inbox after:{epoch}"
        raw_msgs = _fetch_messages(service, query, max_results=max_results)

        results = []
        for m in raw_msgs:
            try:
                detail = _get_message_detail(service, m["id"])
                msg_dict = _msg_to_dict(detail, "inbox")
                if filter_noise and _is_noise(msg_dict["from"], msg_dict["subject"]):
                    continue
                results.append(msg_dict)
            except Exception as e:
                print(f"[gmail_fetch] inbox msg {m.get('id')} error: {e}", file=sys.stderr)
                continue

        print(f"[gmail_fetch] inbox: {len(results)} messages (period={period_days}d)", file=sys.stderr)
        return results

    except Exception as e:
        print(f"[gmail_fetch] fetch_inbox failed: {e}", file=sys.stderr)
        return []


def fetch_sent(period_days: int = 30, filter_noise: bool = True, max_results: int = 200) -> list[dict]:
    """
    Fetch sent messages from the last `period_days` days.
    Returns list of message dicts.
    """
    if not _GOOGLE_AVAILABLE:
        print("[gmail_fetch] google libs not available, skipping", file=sys.stderr)
        return []

    try:
        service = _build_service()
        epoch = _epoch_from_days_ago(period_days)
        query = f"in:sent after:{epoch}"
        raw_msgs = _fetch_messages(service, query, max_results=max_results)

        results = []
        for m in raw_msgs:
            try:
                detail = _get_message_detail(service, m["id"])
                msg_dict = _msg_to_dict(detail, "sent")
                if filter_noise and _is_noise(msg_dict["to"], msg_dict["subject"]):
                    continue
                results.append(msg_dict)
            except Exception as e:
                print(f"[gmail_fetch] sent msg {m.get('id')} error: {e}", file=sys.stderr)
                continue

        print(f"[gmail_fetch] sent: {len(results)} messages (period={period_days}d)", file=sys.stderr)
        return results

    except Exception as e:
        print(f"[gmail_fetch] fetch_sent failed: {e}", file=sys.stderr)
        return []


def fetch_threads_awaiting_reply(period_days: int = 30) -> list[dict]:
    """
    Find sent messages where the thread has no subsequent reply.
    These are conversations Author started that haven't gotten a response.
    """
    if not _GOOGLE_AVAILABLE:
        return []

    try:
        service = _build_service()
        epoch = _epoch_from_days_ago(period_days)
        # Sent messages not in a thread with newer messages
        query = f"in:sent after:{epoch} -in:inbox"
        raw_msgs = _fetch_messages(service, query, max_results=150)

        awaiting = []
        seen_threads: set[str] = set()

        for m in raw_msgs:
            thread_id = m.get("threadId", "")
            if thread_id in seen_threads:
                continue
            seen_threads.add(thread_id)

            try:
                thread = service.users().threads().get(userId="me", id=thread_id).execute()
                msgs_in_thread = thread.get("messages", [])
                # If last message is from me (sent), no reply yet
                if not msgs_in_thread:
                    continue
                last_msg = msgs_in_thread[-1]
                last_labels = last_msg.get("labelIds", [])
                if "SENT" in last_labels and "INBOX" not in last_labels:
                    detail = _get_message_detail(service, m["id"])
                    msg_dict = _msg_to_dict(detail, "awaiting_reply")
                    awaiting.append(msg_dict)
            except Exception as e:
                print(f"[gmail_fetch] thread {thread_id} error: {e}", file=sys.stderr)
                continue

        print(f"[gmail_fetch] awaiting_reply: {len(awaiting)} threads", file=sys.stderr)
        return awaiting

    except Exception as e:
        print(f"[gmail_fetch] fetch_threads_awaiting_reply failed: {e}", file=sys.stderr)
        return []


if __name__ == "__main__":
    import json as _json
    msgs = fetch_inbox(period_days=7)
    print(_json.dumps(msgs[:5], ensure_ascii=False, indent=2))
