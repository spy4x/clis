import os
import time
import unittest
from contextlib import redirect_stderr
from datetime import datetime
from io import StringIO
from unittest.mock import Mock, patch

from planning import run


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.call = Mock()
        self.addCleanup(time.tzset)
        self.enterContext(patch.dict(os.environ, TZ="Europe/Berlin"))
        time.tzset()
        clock = self.enterContext(patch("planning.datetime", wraps=datetime))
        clock.now.return_value = datetime(2026, 3, 29, 14, 30)

    def test_today_spans_the_short_local_day(self):
        result = run("calendar", ["today"], self.call)
        self.call.assert_called_once_with(
            "query_events", dateFrom="2026-03-29T00:00:00+01:00", dateTo="2026-03-30T00:00:00+02:00"
        )
        self.assertIs(result, self.call.return_value)

    def test_week_includes_today_and_the_next_six_days(self):
        run("calendar", ["week"], self.call)
        self.call.assert_called_once_with(
            "query_events", dateFrom="2026-03-29T00:00:00+01:00", dateTo="2026-04-05T00:00:00+02:00"
        )

    def test_calendar_search_has_no_date_restriction(self):
        run("calendar", ["search", "Team review"], self.call)
        self.call.assert_called_once_with("query_events", text="Team review")

    def test_open_includes_in_progress_and_unmarked_tasks(self):
        run("tasks", ["open"], self.call)
        self.call.assert_called_once_with("query_todos")

    def test_task_search_also_finds_closed_tasks(self):
        run("tasks", ["search", "Team review"], self.call)
        self.call.assert_called_once_with("query_todos", text="Team review", includeCompleted=True)

    def test_overdue_excludes_whole_day_tasks_due_today_and_keeps_warnings(self):
        late = [{"due": "2026-03-28"}, {"due": "2026-03-29T10:00:00Z"}]
        self.call.return_value = {
            "todos": [*late, {"due": "2026-03-29"}],
            "total": 3,
            "overdue": 2,
            "byStatus": {"NONE": 3},
            "byPriority": {"none": 3},
            "truncated": False,
            "unreadable": 1,
        }
        result = run("tasks", ["overdue"], self.call)
        self.call.assert_called_once_with(
            "query_todos", dueBefore="2026-03-29T14:30:00+02:00", limit=200
        )
        self.assertEqual(result, {"todos": late, "total": 2, "truncated": False, "unreadable": 1})

    def test_truncated_overdue_count_includes_tasks_beyond_the_page(self):
        self.call.return_value = {
            "todos": [{"due": "2026-03-28"}], "overdue": 220, "total": 225, "truncated": True
        }
        result = run("tasks", ["overdue"], self.call)
        self.assertEqual(result["total"], 220)
        self.assertTrue(result["truncated"])

    def test_invalid_commands_never_call_the_server(self):
        invalid = [("calendar", ["delete"]), ("tasks", ["search"]), ("tasks", ["today"])]
        for command, args in invalid:
            with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(
                SystemExit
            ):
                run(command, args, self.call)
        self.call.assert_not_called()

    def test_bad_search_never_echoes_private_terms(self):
        with redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit):
            run("calendar", ["search", "private", "diagnostic"], self.call)
        self.assertNotIn("diagnostic", err.getvalue())
