import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


# A launcher fixture exercising the wire protocol without a network or credentials.
SERVER = """
import json, sys
from pathlib import Path

print("private diagnostic", file=sys.stderr)
mode = sys.argv[1]
with open("calls", "a") as log:
    print(json.dumps(sys.argv[2:]), file=log)
if mode == "telegram":
    body = sys.stdin.read()
    output = {"id": 123, "chat": body} if sys.argv[2] == "send" else []
    print(json.dumps({"success": True, "output": output}))
elif mode == "bad_receipt":
    print('{"success":true,"output":null}')
elif mode == "failed":
    print('{"success": false, "error": "private failure"}')
elif mode == "drop":
    sys.exit(1)
else:
    init = json.loads(input())
    assert init["method"] == "initialize"
    def reply(request, result):
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
    reply(init, {"protocolVersion": init["params"]["protocolVersion"],
                 "capabilities": {}, "serverInfo": {"name": "fixture", "version": "1"}})
    assert json.loads(input()) == {"jsonrpc": "2.0", "method": "notifications/initialized"}
    print('{"jsonrpc":"2.0","method":"notifications/tools/list_changed"}', flush=True)
    req = json.loads(input())
    assert req["method"] == "tools/call"
    if req["params"]["name"] in ("create_todo", "update_event"):
        Path("request").write_text(json.dumps(req["params"]))
    else:
        assert req["params"] == {"name":"query_todos", "arguments":{}}
    if mode == "rpc_error":
        print(json.dumps({"jsonrpc":"2.0","id":req["id"],
                          "error":{"code":-1,"message":"private error"}}), flush=True)
    else:
        reply(req, json.loads(mode))
    assert not sys.stdin.read()
    Path("closed").touch()
"""


class CliTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        location = self.home / "bin"
        location.mkdir()
        self.cli = location / "agent-cli"
        shutil.copy(Path(__file__).with_name("agent-cli"), self.cli)
        (self.home / "agent-cli").symlink_to(self.cli)
        (self.home / "tasks").symlink_to(self.cli)
        for module in ("mail_commands.py", "planning.py"):
            shutil.copy(Path(__file__).with_name(module), location)
        (self.home / "planning.py").write_text('raise RuntimeError("untrusted cwd")')
        (self.home / "server.py").write_text(SERVER)
        self.config = self.home / ".config/clis/config.json"
        self.config.parent.mkdir(parents=True)

    def configure(self, mode, **options):
        entry = {"command": [sys.executable, "server.py", mode], **options}
        self.config.write_text(json.dumps({"calendar": entry, "telegram": entry}))

    def invoke(self, *args, text="", name="agent-cli", fail=False):
        result = subprocess.run(
            [self.home / name, *args], cwd=self.home, input=text, text=True,
            env={"HOME": str(self.home), "PATH": os.defpath}, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode != 0, fail, result)
        self.assertNotIn("private", result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout + result.stderr

    def test_help_before_config(self):
        self.assertIn("telegram", self.invoke("--help"))
        self.assertIn("send", self.invoke("telegram", "--help"))

    def test_telegram_passes_arguments_and_stdin_literally(self):
        self.configure("telegram", allow_send=True)
        self.invoke("telegram", "find", "test *")
        body = "Sample & text\nline two\n"
        reply = self.invoke("telegram", "send", "me", text=body)
        self.assertEqual(json.loads(reply), {"id": 123, "chat": body})
        self.assertEqual((self.home / "calls").read_text().splitlines(),
                         ['["find", "test *"]', '["send", "me"]'])

    def test_send_checks_opt_in_and_nonempty_body_before_launch(self):
        for options in ({}, {"allow_send": "true"}, {"allow_send": False}):
            self.configure("telegram", **options)
            self.invoke("telegram", "send", "me", text="hello", fail=True)
        self.configure("telegram", allow_send=True)
        self.invoke("telegram", "send", "me", text=" ", fail=True)
        self.assertFalse((self.home / "calls").exists())

    def test_telegram_failed_or_lost_receipt_is_never_retried(self):
        for mode in ("failed", "drop", "bad_receipt"):
            self.configure(mode, allow_send=True)
            error = self.invoke("telegram", "send", "me", text="test", fail=True)
            self.assertIn("check", error.lower())
        self.assertEqual(len((self.home / "calls").read_text().splitlines()), 3)

    def test_tasks_share_calendar_and_decode_mcp_results(self):
        for text, structured, expected in [('{"n":2}', {}, {"n": 2}), ("ok", {}, "ok"),
                ("ignored", {"structuredContent": {"n": 3}}, {"n": 3})]:
            self.configure(json.dumps({"content": [{"type": "text", "text": text}], **structured}))
            self.assertEqual(json.loads(self.invoke("open", name="tasks")), expected)
            self.assertTrue((self.home / "closed").exists())
            (self.home / "closed").unlink()

    def test_config_rejects_relative_launchers(self):
        self.config.write_text(json.dumps({"telegram": {"command": ["python3", "server.py", "telegram"]}}))
        self.invoke("telegram", "find", "test", fail=True)
        self.assertFalse((self.home / "calls").exists())

    def test_errors_disclose_no_server_text(self):
        for mode in ("rpc_error", '{"isError":true,"content":[{"type":"text","text":"private"}]}'):
            self.configure(mode)
            self.invoke("tasks", "open", fail=True)

    def test_only_valid_server_http_status_is_disclosed(self):
        for status in ("402", "599", "399", "600", "402 private", "4020", "4١٢"):
            text = json.dumps({"error": "unexpected status " + status, "code": "Server"})
            self.configure(json.dumps({"isError": True, "content": [{"type": "text", "text": text}]}))
            message = json.loads(self.invoke("tasks", "open", fail=True))["error"]
            if status in ("402", "599"):
                self.assertIn("HTTP " + status, message)
            else:
                self.assertNotIn(status, message)
                self.assertNotIn("HTTP", message)

    def test_create_requires_boolean_opt_in_before_launch(self):
        task = '{"calendarUrl":"https://example.org/work/","summary":"Prepare"}'
        for options in ({}, {"allow_write": "true"}, {"allow_write": 1}, {"allow_write": False}):
            self.configure("drop", **options)
            message = self.invoke("create", name="tasks", text=task, fail=True)
            self.assertIn("allow_write", message)
        self.assertFalse((self.home / "calls").exists())

    def test_write_uses_shared_calendar_config_and_checks_receipt(self):
        task = {"calendarUrl": "https://example.org/work/", "summary": "Prepare"}
        receipt = {"url": "https://example.org/work/1.ics", "etag": '"new"', "uid": "1"}
        self.configure(json.dumps({"structuredContent": receipt}), allow_write=True)
        result = self.invoke("create", name="tasks", text=json.dumps(task))
        self.assertEqual(json.loads(result), receipt)
        expected = {"name": "create_todo", "arguments": task}
        self.assertEqual(json.loads((self.home / "request").read_text()), expected)

    def test_uncertain_write_prompts_recheck_without_retry_or_server_text(self):
        event = {"url": "https://example.org/work/1.ics", "etag": '"old"', "summary": "Review"}
        for mode in ("drop", "rpc_error", '{"structuredContent":{"error":"private"}}',
                     '{"isError":true,"content":[{"type":"text","text":"private"}]}'):
            self.configure(mode, allow_write=True)
            result = self.invoke("calendar", "edit", text=json.dumps(event), fail=True)
            self.assertIn("check", result.lower())
        self.assertEqual(len((self.home / "calls").read_text().splitlines()), 4)
