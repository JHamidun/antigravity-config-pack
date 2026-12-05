"""
Google Calendar fetcher for promise-tracker.
Uses the same OAuth token as gmail_fetch.
"""
from __future__ import annotations
import sys
import os
import json
from datetime import datetime, timedelta, timezone
from typing import Any

sys.stdout.reconfigure(encoding="utf-8")

OAUTH_TOKEN_PATH = os.environ.get(
    "GOOGLE_OAUTH_TOKEN_PATH",
    os.path.expanduser("~/.gemini/google_oauth_token.json"),
)
MY_EMAIL = os.environ.get("OWNER_EMAIL", "")

try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    _GOOGLE_AVAILABLE = True
except ImportError:
    _GOOGLE_AVAILABLE = False


def _get_credentials() -> Any:
    if not _GOOGLE_AVAILABLE:
        raise RuntimeError("google-auth is required")
    with open(OAUTH_TOKEN_PATH) as f:
        token_data = json.load(f)
    creds = Credentials.from_authorized_user_info(token_data)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(OAUTH_TOKEN_PATH, "w") as f:
            json.dump(json.loads(creds.to_json()), f, indent=2)
    return creds


def _build_service() -> Any:
    creds = _get_credentials()
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def _parse_attendees(attendees: list[dict]) -> list[dict]:
    result = []
    for a in attendees:
        result.append({
            "email": a.get("email", ""),
            "name": a.get("displayName", ""),
            "response": a.get("responseStatus", ""),
            "is_organizer": a.get("organizer", False),
            "is_self": a.get("self", False),
        })
    return result


def _parse_datetime(dt_obj: dict | None) -> str | None:
    if not dt_obj:
        return None
    # All-day event uses 'date', timed event uses 'dateTime'
    val = dt_obj.get("dateTime") or dt_obj.get("date")
    return val


def fetch_events(period_days: int = 30, calendar_id: str = "primary") -> list[dict]:
    """
    Fetch calendar events for the last `period_days` days.
    Returns list of event dicts with attendees.
    """
    if not _GOOGLE_AVAILABLE:
        print("[calendar_fetch] google libs not available, skipping", file=sys.stderr)
        return []

    try:
        service = _build_service()
        now = datetime.now(timezone.utc)
        time_min = (now - timedelta(days=period_days)).isoformat()
        time_max = now.isoformat()

        events_result = service.events().list(
            calendarId=calendar_id,
            timeMin=time_min,
            timeMax=time_max,
            maxResults=250,
            singleEvents=True,
            orderBy="startTime",
        ).execute()

        events = events_result.get("items", [])
        results = []

        for ev in events:
            start = _parse_datetime(ev.get("start"))
            end = _parse_datetime(ev.get("end"))
            attendees = _parse_attendees(ev.get("attendees", []))

            # Filter out solo events (no other attendees)
            external_attendees = [
                a for a in attendees
                if not a["is_self"] and MY_EMAIL not in a["email"]
            ]

            result = {
                "event_id": ev.get("id", ""),
                "summary": ev.get("summary", ""),
                "description": (ev.get("description") or "")[:500],
                "start": start,
                "end": end,
                "location": ev.get("location", ""),
                "attendees": attendees,
                "external_attendee_count": len(external_attendees),
                "external_attendees": external_attendees,
                "organizer": ev.get("organizer", {}).get("email", ""),
                "status": ev.get("status", ""),
                "html_link": ev.get("htmlLink", ""),
                "recurring": bool(ev.get("recurringEventId")),
            }
            results.append(result)

        print(f"[calendar_fetch] fetched {len(results)} events (period={period_days}d)", file=sys.stderr)
        return results

    except Exception as e:
        print(f"[calendar_fetch] fetch_events failed: {e}", file=sys.stderr)
        return []


def fetch_upcoming_events(days_ahead: int = 7, calendar_id: str = "primary") -> list[dict]:
    """
    Fetch upcoming events in the next `days_ahead` days.
    Useful for finding meetings where prep/action items are expected.
    """
    if not _GOOGLE_AVAILABLE:
        return []

    try:
        service = _build_service()
        now = datetime.now(timezone.utc)
        time_min = now.isoformat()
        time_max = (now + timedelta(days=days_ahead)).isoformat()

        events_result = service.events().list(
            calendarId=calendar_id,
            timeMin=time_min,
            timeMax=time_max,
            maxResults=50,
            singleEvents=True,
            orderBy="startTime",
        ).execute()

        events = events_result.get("items", [])
        results = []

        for ev in events:
            attendees = _parse_attendees(ev.get("attendees", []))
            external_attendees = [
                a for a in attendees
                if not a["is_self"] and MY_EMAIL not in a["email"]
            ]
            results.append({
                "event_id": ev.get("id", ""),
                "summary": ev.get("summary", ""),
                "description": (ev.get("description") or "")[:500],
                "start": _parse_datetime(ev.get("start")),
                "end": _parse_datetime(ev.get("end")),
                "attendees": attendees,
                "external_attendees": external_attendees,
                "html_link": ev.get("htmlLink", ""),
            })

        print(f"[calendar_fetch] upcoming {len(results)} events ({days_ahead}d ahead)", file=sys.stderr)
        return results

    except Exception as e:
        print(f"[calendar_fetch] fetch_upcoming_events failed: {e}", file=sys.stderr)
        return []


if __name__ == "__main__":
    import json as _json
    events = fetch_events(period_days=14)
    print(_json.dumps(events[:5], ensure_ascii=False, indent=2))
