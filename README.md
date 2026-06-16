# google-calendar-mcp

A small, self-contained [MCP](https://modelcontextprotocol.io) server for Google Calendar,
authenticated via a **Google Service Account** (no interactive OAuth).

Full-featured: list/search/get/create/update/delete events, recurrence, reminders,
quick-add (natural language), free/busy, recurring instances, move, colors.

## Requirements
- Python 3.10+
- A Google Cloud **service account** with the Calendar API enabled
- A Google Calendar shared with the service account's email (Make changes to events)

## Configuration (environment variables)
| Variable | Description |
|---|---|
| `GOOGLE_APPLICATION_CREDENTIALS` | Path to the service-account JSON key file |
| `GOOGLE_CALENDAR_ID` | Target calendar id, e.g. `your_calendar_id@group.calendar.google.com` |

> The service-account JSON key is a **secret** — never commit it (see `.gitignore`).

## Run (via uv / uvx)
```bash
GOOGLE_APPLICATION_CREDENTIALS=/path/to/service-account.json \
GOOGLE_CALENDAR_ID=your_calendar_id@group.calendar.google.com \
uvx --with "mcp>=1.2.0,<1.8.0" --with google-auth --with google-api-python-client \
    python3 server.py
```

## Register in Claude Code
```bash
claude mcp add-json google-calendar '{
  "command": "uvx",
  "args": ["--with","mcp>=1.2.0,<1.8.0","--with","google-auth","--with","google-api-python-client","python3","/abs/path/to/server.py"],
  "env": {
    "GOOGLE_APPLICATION_CREDENTIALS": "/abs/path/to/service-account.json",
    "GOOGLE_CALENDAR_ID": "your_calendar_id@group.calendar.google.com"
  }
}' -s user
```

## License
MIT
