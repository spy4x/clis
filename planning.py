"""Read calendar events and tasks in the local time zone."""

import argparse
from datetime import datetime, time, timedelta


class Parser(argparse.ArgumentParser):
    def error(self, message):
        super().error("Invalid arguments. See --help.")


def run(command: str, args: list[str], call):
    """Resolve one read-only command, keeping local midnight across clock changes."""
    parser = Parser(prog=command)
    actions = parser.add_subparsers(dest="action", required=True)
    if command == "calendar":
        actions.add_parser("today", help="Show today's events")
        actions.add_parser("week", help="Show seven days starting today")
    else:
        actions.add_parser("open", help="List open tasks")
        actions.add_parser("overdue", help="List open tasks past their due date or time")
    actions.add_parser("search", help=f"Search all {command} entries").add_argument("text")
    options = parser.parse_args(args)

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
