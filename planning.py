"""Manage calendar events and tasks in the local time zone."""

import argparse
import json
import re
import sys
from datetime import datetime, time, timedelta


class Parser(argparse.ArgumentParser):
    def error(self, message):
        super().error("Invalid arguments. See --help.")


COMMON = {"summary", "description", "start", "categories", "alarms", "rrule"}
FIELDS = {
    "event": COMMON | {"location", "end"},
    "todo": COMMON | {"due", "priority", "status", "percentComplete", "parent", "sortOrder"},
}


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field")
    return fields


def write(kind, action, call):
    """Check the write envelope before sending one request. The backend validates field values."""
    try:
        data = json.load(sys.stdin, object_pairs_hook=unique_fields)
        json.dumps(data, allow_nan=False)
    except ValueError:
        raise ValueError("Provide valid JSON with no duplicate fields on stdin.") from None
    if not isinstance(data, dict):
        raise ValueError("Provide a JSON object on stdin.")
    create = action == "create"
    allowed = FIELDS[kind] | ({"calendarUrl", "uid"} if create else {"url", "etag"})
    if data.keys() - allowed:
        raise ValueError("Unknown field. Check the event or task fields in the README.")
    alarms = data.get("alarms")
    if alarms is not None and (not isinstance(alarms, list) or any(
        not isinstance(alarm, dict) or set(alarm) not in ({"before"}, {"at"}) for alarm in alarms
    )):
        raise ValueError("Each alarm needs just before or at.")
    required = {"calendarUrl", "summary"} if create else {"url", "etag"}
    if "summary" in data:
        required.add("summary")
    if kind == "event" and (create or "start" in data):
        required.add("start")
        if create and "T" in str(data.get("start")):
            required.add("end")
    for key in sorted(required):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"Provide a nonempty {key}.")
    if not create:
        if not re.fullmatch(r'"[!#-~]+"', data["etag"]):
            raise ValueError("Use the saved strong etag including its quotes.")
        if not FIELDS[kind].intersection(data):
            raise ValueError("Include at least one field to change.")

    try:
        result = call(f"{'create' if create else 'update'}_{kind}", **data)
        if not isinstance(result["url"], str) or not result["url"].strip():
            raise RuntimeError
        if result["etag"] is not None and not isinstance(result["etag"], str):
            raise RuntimeError
        return result
    except (Exception, KeyboardInterrupt):
        raise ValueError("Write unconfirmed. Check the calendar or task before retrying.") from None


def run(command: str, args: list[str], call, *, allow_write=False):
    """Resolve one command, keeping local midnight across clock changes."""
    kind = "event" if command == "calendar" else "todo"
    parser = Parser(prog=command, epilog=f"Example: {command} create < {kind}.json")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="List calendars and their URLs")
    actions.add_parser("get", help=f"Read one {kind} and its etag").add_argument("url")
    fields = "calendarUrl, summary" + (", start, plus end if timed" if kind == "event" else "")
    actions.add_parser("create", help=f"Create from JSON on stdin ({fields})",
                       description=f"Provide {fields}. Example: {command} create < {kind}.json")
    actions.add_parser(
        "edit", help="Read url, saved etag and changes as JSON on stdin",
        description=f"Provide url, saved etag and changes. Example: {command} edit < patch.json",
    )
    if command == "calendar":
        actions.add_parser("today", help="Show today's events")
        actions.add_parser("week", help="Show seven days starting today")
    else:
        actions.add_parser("open", help="List open tasks")
        actions.add_parser("overdue", help="List open tasks past their due date or time")
    actions.add_parser("search", help=f"Search all {command} entries").add_argument("text")
    options = parser.parse_args(args)

    if options.action == "list":
        return call("list_calendars")
    if options.action == "get":
        return call(f"get_{kind}", url=options.url)
    if options.action in ("create", "edit"):
        if allow_write is not True:
            raise ValueError("Calendar writes require calendar.allow_write set to true.")
        return write(kind, options.action, call)

    if options.action == "search":
        if not options.text.strip():
            parser.error("Enter text to search for.")
        if command == "calendar":
            return call("query_events", text=options.text)
        return call("query_todos", text=options.text, includeCompleted=True)

    now = datetime.now().astimezone()
    if command == "calendar":
        start = datetime.combine(now.date(), time.min)
        end = start + timedelta(days=1 if options.action == "today" else 7)
        return call(
            "query_events",
            dateFrom=start.astimezone().isoformat(),
            dateTo=end.astimezone().isoformat(),
        )

    if options.action == "open":
        return call("query_todos")

    # dueBefore tests the start of an all-day task's due date. It stays open all day.
    result = call("query_todos", dueBefore=now.isoformat(timespec="seconds"), limit=200)
    today = now.date().isoformat()
    todos = [task for task in result["todos"] if task["due"] != today]
    warnings = {k: result[k] for k in ("unreadable", "failedCalendars") if k in result}
    return {
        **warnings, "todos": todos, "total": result["overdue"], "truncated": result["truncated"]
    }
