#!/usr/bin/env python3
"""
Google Calendar MCP Server — full-featured version.
Supports: CRUD events, recurrence, reminders, quickAdd, freebusy, recurring instances, move, colors.
Auth: Google Service Account.
"""

import logging
import os
import pathlib
import sys
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Optional

from google.oauth2 import service_account
from googleapiclient.discovery import build, Resource
from mcp.server.fastmcp import FastMCP, Context

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("google-calendar-mcp")

CALENDAR_ID = os.environ.get("GOOGLE_CALENDAR_ID", "")


@dataclass
class AppContext:
    calendar_service: Optional[Resource] = None


@asynccontextmanager
async def app_lifespan(server: FastMCP) -> AsyncIterator[AppContext]:
    context = AppContext()
    try:
        credentials_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        if not credentials_path:
            logger.error("GOOGLE_APPLICATION_CREDENTIALS not set.")
            yield context
            return
        if not CALENDAR_ID:
            logger.error("GOOGLE_CALENDAR_ID not set.")
            yield context
            return

        credentials_path = str(pathlib.Path(credentials_path).expanduser().resolve())
        credentials = service_account.Credentials.from_service_account_file(
            credentials_path,
            scopes=["https://www.googleapis.com/auth/calendar"],
        )
        context.calendar_service = build("calendar", "v3", credentials=credentials)
        logger.info("Google Calendar service initialized successfully")
        yield context
    except Exception as e:
        logger.error(f"Failed to initialize: {e}")
        yield context
    finally:
        logger.info("Shutting down")


mcp = FastMCP(
    "google-calendar",
    description="Google Calendar MCP Server (Service Account, full-featured)",
    lifespan=app_lifespan,
)


def _svc(ctx: Context) -> Resource:
    app_ctx: AppContext = ctx.request_context.lifespan_context
    if not app_ctx.calendar_service:
        raise RuntimeError("Google Calendar service not initialized.")
    return app_ctx.calendar_service


def _cal(calendarId: Optional[str] = None) -> str:
    return calendarId or CALENDAR_ID


def _format_event(ev: dict) -> str:
    start = ev.get("start", {})
    end = ev.get("end", {})
    s = start.get("dateTime", start.get("date", "?"))
    e = end.get("dateTime", end.get("date", "?"))
    summary = ev.get("summary", "(no title)")
    eid = ev.get("id", "?")
    parts = [f"{summary} | {s} → {e} | id: {eid}"]

    if ev.get("location"):
        parts.append(f"  location: {ev['location']}")
    if ev.get("description"):
        desc = ev["description"][:200]
        parts.append(f"  description: {desc}")
    if ev.get("recurrence"):
        parts.append(f"  recurrence: {ev['recurrence']}")
    if ev.get("recurringEventId"):
        parts.append(f"  recurringEventId: {ev['recurringEventId']}")
    if ev.get("htmlLink"):
        parts.append(f"  link: {ev['htmlLink']}")
    if ev.get("hangoutLink"):
        parts.append(f"  meet: {ev['hangoutLink']}")
    if ev.get("colorId"):
        parts.append(f"  colorId: {ev['colorId']}")
    if ev.get("status") and ev["status"] != "confirmed":
        parts.append(f"  status: {ev['status']}")

    reminders = ev.get("reminders", {})
    if reminders.get("overrides"):
        r = ", ".join(f"{o['method']}:{o['minutes']}min" for o in reminders["overrides"])
        parts.append(f"  reminders: {r}")

    attendees = ev.get("attendees", [])
    if attendees:
        att = ", ".join(a.get("email", "?") for a in attendees[:5])
        if len(attendees) > 5:
            att += f" (+{len(attendees)-5} more)"
        parts.append(f"  attendees: {att}")

    return "\n".join(parts)


def _build_event_body(
    summary: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    timeZone: Optional[str] = None,
    description: Optional[str] = None,
    location: Optional[str] = None,
    colorId: Optional[str] = None,
    recurrence: Optional[str] = None,
    reminders_json=None,
    visibility: Optional[str] = None,
    transparency: Optional[str] = None,
    status: Optional[str] = None,
) -> dict:
    """Build event body from parameters. Only includes non-None fields."""
    import json as _json

    body = {}
    if summary is not None:
        body["summary"] = summary
    if description is not None:
        body["description"] = description
    if location is not None:
        body["location"] = location
    if colorId is not None:
        body["colorId"] = colorId
    if visibility is not None:
        body["visibility"] = visibility
    if transparency is not None:
        body["transparency"] = transparency
    if status is not None:
        body["status"] = status

    tz = timeZone or "Europe/Moscow"
    if start is not None:
        if "T" in start:
            body["start"] = {"dateTime": start, "timeZone": tz}
        else:
            body["start"] = {"date": start}
    if end is not None:
        if "T" in end:
            body["end"] = {"dateTime": end, "timeZone": tz}
        else:
            body["end"] = {"date": end}

    if recurrence is not None:
        body["recurrence"] = [r.strip() for r in recurrence.split(";;")] if ";;" in recurrence else [recurrence]

    if reminders_json is not None:
        if isinstance(reminders_json, dict):
            body["reminders"] = reminders_json
        elif isinstance(reminders_json, str):
            try:
                body["reminders"] = _json.loads(reminders_json)
            except _json.JSONDecodeError:
                pass

    return body


# ============================================================
# Tier 1 — CRITICAL (MVP)
# ============================================================

@mcp.tool(name="list-calendars")
async def list_calendars_tool(ctx: Context) -> Any:
    """Return only the GOOGLE_CALENDAR_ID as the available calendar."""
    return {"id": CALENDAR_ID}


@mcp.tool(name="list-events")
async def list_events_tool(
    calendarId: Optional[str] = None,
    timeMin: Optional[str] = None,
    timeMax: Optional[str] = None,
    maxResults: Optional[int] = None,
    q: Optional[str] = None,
    orderBy: Optional[str] = None,
    showDeleted: Optional[bool] = None,
    ctx: Context = None,
) -> Any:
    """List events from a calendar. Use timeMin/timeMax (RFC3339) to filter by date range. Use q for text search. orderBy: 'startTime' (requires singleEvents=True, set automatically) or 'updated'."""
    try:
        svc = _svc(ctx)
        kwargs = {"calendarId": _cal(calendarId)}

        single = False
        if orderBy == "startTime" or orderBy is None:
            kwargs["orderBy"] = "startTime"
            kwargs["singleEvents"] = True
            single = True
        elif orderBy == "updated":
            kwargs["orderBy"] = "updated"

        if timeMin:
            kwargs["timeMin"] = timeMin
        if timeMax:
            kwargs["timeMax"] = timeMax
        if maxResults:
            kwargs["maxResults"] = maxResults
        if q:
            kwargs["q"] = q
        if showDeleted is not None:
            kwargs["showDeleted"] = showDeleted

        result = svc.events().list(**kwargs).execute()
        events = result.get("items", [])
        if not events:
            return "No events found."
        return "\n\n".join(_format_event(ev) for ev in events)
    except Exception as e:
        return f"Error: {e}"


@mcp.tool(name="search-events")
async def search_events_tool(
    query: str,
    calendarId: Optional[str] = None,
    timeMin: Optional[str] = None,
    timeMax: Optional[str] = None,
    maxResults: Optional[int] = None,
    ctx: Context = None,
) -> Any:
    """Search for events by text query (searches summary, description, location, attendees)."""
    try:
        svc = _svc(ctx)
        kwargs = {
            "calendarId": _cal(calendarId),
            "q": query,
            "singleEvents": True,
            "orderBy": "startTime",
        }
        if timeMin:
            kwargs["timeMin"] = timeMin
        if timeMax:
            kwargs["timeMax"] = timeMax
        if maxResults:
            kwargs["maxResults"] = maxResults

        result = svc.events().list(**kwargs).execute()
        events = result.get("items", [])
        if not events:
            return f"No events matching '{query}'."
        return "\n\n".join(_format_event(ev) for ev in events)
    except Exception as e:
        return f"Error: {e}"


@mcp.tool(name="get-event")
async def get_event_tool(
    eventId: str,
    calendarId: Optional[str] = None,
    ctx: Context = None,
) -> Any:
    """Get a single event by its ID. Returns full event details."""
    try:
        svc = _svc(ctx)
        ev = svc.events().get(calendarId=_cal(calendarId), eventId=eventId).execute()
        return _format_event(ev)
    except Exception as e:
        return f"Error: {e}"


@mcp.tool(name="create-event")
async def create_event_tool(
    summary: str,
    start: str,
    end: str,
    timeZone: Optional[str] = None,
    description: Optional[str] = None,
    location: Optional[str] = None,
    colorId: Optional[str] = None,
    recurrence: Optional[str] = None,
    reminders_json=None,
    visibility: Optional[str] = None,
    transparency: Optional[str] = None,
    calendarId: Optional[str] = None,
    ctx: Context = None,
) -> Any:
    """Create a new calendar event.

    Args:
        summary: Event title.
        start: Start time (RFC3339 like '2026-02-22T10:00:00' for timed, or '2026-02-22' for all-day).
        end: End time (same format; for all-day, end date is exclusive).
        timeZone: IANA timezone (default: Europe/Moscow).
        description: Event description (supports HTML).
        location: Location text or URL.
        colorId: Color ID ('1'-'11', use list-colors to see options).
        recurrence: RRULE string like 'RRULE:FREQ=WEEKLY;UNTIL=20260324T235959Z'. For multiple rules, separate with ';;'.
        reminders_json: JSON string like '{"useDefault":false,"overrides":[{"method":"popup","minutes":10}]}' or a dict.
        visibility: 'default', 'public', 'private', 'confidential'.
        transparency: 'opaque' (busy) or 'transparent' (free).
        calendarId: Calendar ID (defaults to GOOGLE_CALENDAR_ID).
    """
    try:
        svc = _svc(ctx)
        body = _build_event_body(
            summary=summary, start=start, end=end, timeZone=timeZone,
            description=description, location=location, colorId=colorId,
            recurrence=recurrence, reminders_json=reminders_json,
            visibility=visibility, transparency=transparency,
        )
        ev = svc.events().insert(calendarId=_cal(calendarId), body=body).execute()
        return f"Event created: {ev.get('summary')} (id: {ev.get('id')})"
    except Exception as e:
        return f"Error: {e}"


@mcp.tool(name="update-event")
async def update_event_tool(
    eventId: str,
    summary: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    timeZone: Optional[str] = None,
    description: Optional[str] = None,
    location: Optional[str] = None,
    colorId: Optional[str] = None,
    recurrence: Optional[str] = None,
    reminders_json=None,
    visibility: Optional[str] = None,
    transparency: Optional[str] = None,
    status: Optional[str] = None,
    calendarId: Optional[str] = None,
    ctx: Context = None,
) -> Any:
    """Update an existing event (partial update — only specified fields are changed).

    Args:
        eventId: ID of the event to update.
        summary: New title.
        start: New start time.
        end: New end time.
        timeZone: IANA timezone.
        description: New description.
        location: New location.
        colorId: New color ID.
        recurrence: New recurrence rule(s).
        reminders_json: New reminders as JSON string or dict.
        visibility: 'default', 'public', 'private', 'confidential'.
        transparency: 'opaque' or 'transparent'.
        status: 'confirmed', 'tentative', 'cancelled'.
        calendarId: Calendar ID (defaults to GOOGLE_CALENDAR_ID).
    """
    try:
        svc = _svc(ctx)
        body = _build_event_body(
            summary=summary, start=start, end=end, timeZone=timeZone,
            description=description, location=location, colorId=colorId,
            recurrence=recurrence, reminders_json=reminders_json,
            visibility=visibility, transparency=transparency, status=status,
        )
        if not body:
            return "Error: no fields provided for update."
        ev = svc.events().patch(
            calendarId=_cal(calendarId), eventId=eventId, body=body
        ).execute()
        return f"Event updated: {ev.get('summary')} (id: {ev.get('id')})"
    except Exception as e:
        return f"Error: {e}"


@mcp.tool(name="delete-event")
async def delete_event_tool(
    eventId: str,
    calendarId: Optional[str] = None,
    ctx: Context = None,
) -> Any:
    """Delete a calendar event by its ID."""
    try:
        svc = _svc(ctx)
        svc.events().delete(calendarId=_cal(calendarId), eventId=eventId).execute()
        return f"Event {eventId} deleted."
    except Exception as e:
        return f"Error: {e}"


@mcp.tool(name="list-colors")
async def list_colors_tool(ctx: Context) -> Any:
    """List available color IDs for calendar events."""
    try:
        svc = _svc(ctx)
        colors = svc.colors().get().execute()
        event_colors = colors.get("event", {})
        lines = []
        for cid in sorted(event_colors.keys(), key=int):
            info = event_colors[cid]
            lines.append(f"  {cid}: bg={info.get('background')} fg={info.get('foreground')}")
        return "Event colors:\n" + "\n".join(lines)
    except Exception as e:
        return f"Error: {e}"


# ============================================================
# Tier 2 — HIGH PRIORITY
# ============================================================

@mcp.tool(name="quick-add-event")
async def quick_add_event_tool(
    text: str,
    calendarId: Optional[str] = None,
    ctx: Context = None,
) -> Any:
    """Create an event from a natural language text string. Google parses the date, time, and title automatically. Examples: 'Lunch tomorrow at noon', 'Meeting Friday 3pm-4pm', 'Dentist May 15 2pm'."""
    try:
        svc = _svc(ctx)
        ev = svc.events().quickAdd(calendarId=_cal(calendarId), text=text).execute()
        return f"Event created: {_format_event(ev)}"
    except Exception as e:
        return f"Error: {e}"


@mcp.tool(name="query-freebusy")
async def query_freebusy_tool(
    timeMin: str,
    timeMax: str,
    calendarId: Optional[str] = None,
    ctx: Context = None,
) -> Any:
    """Check free/busy status for a time range. Returns busy intervals. timeMin and timeMax must be RFC3339."""
    try:
        svc = _svc(ctx)
        cal = _cal(calendarId)
        def _ensure_tz(ts: str) -> str:
            if "T" not in ts:
                return ts
            tail = ts.split("T", 1)[1]
            if tail.endswith("Z") or "+" in tail or "-" in tail:
                return ts
            return ts + "+03:00"

        body = {
            "timeMin": _ensure_tz(timeMin),
            "timeMax": _ensure_tz(timeMax),
            "items": [{"id": cal}],
        }
        result = svc.freebusy().query(body=body).execute()
        cal_data = result.get("calendars", {}).get(cal, {})
        busy = cal_data.get("busy", [])
        if not busy:
            return f"No busy intervals between {timeMin} and {timeMax}. Calendar is free."
        lines = [f"Busy intervals ({len(busy)}):"]
        for b in busy:
            lines.append(f"  {b['start']} → {b['end']}")
        return "\n".join(lines)
    except Exception as e:
        return f"Error: {e}"


@mcp.tool(name="get-recurring-instances")
async def get_recurring_instances_tool(
    eventId: str,
    calendarId: Optional[str] = None,
    timeMin: Optional[str] = None,
    timeMax: Optional[str] = None,
    maxResults: Optional[int] = None,
    ctx: Context = None,
) -> Any:
    """Get all instances of a recurring event. Use timeMin/timeMax to limit the range."""
    try:
        svc = _svc(ctx)
        kwargs = {"calendarId": _cal(calendarId), "eventId": eventId}
        if timeMin:
            kwargs["timeMin"] = timeMin
        if timeMax:
            kwargs["timeMax"] = timeMax
        if maxResults:
            kwargs["maxResults"] = maxResults
        result = svc.events().instances(**kwargs).execute()
        events = result.get("items", [])
        if not events:
            return "No instances found."
        lines = [f"Instances of recurring event ({len(events)}):"]
        for ev in events:
            start = ev.get("start", {}).get("dateTime", ev.get("start", {}).get("date", "?"))
            lines.append(f"  {start} | {ev.get('summary', '?')} | id: {ev.get('id')}")
        return "\n".join(lines)
    except Exception as e:
        return f"Error: {e}"


# ============================================================
# Tier 3 — MEDIUM
# ============================================================

@mcp.tool(name="move-event")
async def move_event_tool(
    eventId: str,
    destinationCalendarId: str,
    calendarId: Optional[str] = None,
    ctx: Context = None,
) -> Any:
    """Move an event to a different calendar."""
    try:
        svc = _svc(ctx)
        ev = svc.events().move(
            calendarId=_cal(calendarId),
            eventId=eventId,
            destination=destinationCalendarId,
        ).execute()
        return f"Event moved: {ev.get('summary')} → calendar {destinationCalendarId}"
    except Exception as e:
        return f"Error: {e}"


# ============================================================
# Entry point
# ============================================================

def main() -> None:
    try:
        mcp.run()
    except KeyboardInterrupt:
        logger.info("Server stopped by user")
    except Exception as e:
        logger.error(f"Unhandled exception: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
