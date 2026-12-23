import io
import unittest
from unittest.mock import Mock, call, patch

from mail_commands import run


class MailTests(unittest.TestCase):
    def setUp(self):
        self.config = {"account": "work", "allow_send": True}
        self.sender = "alice@example.com"
        self.source = dict(email_id="42", sender="Alice <alice@example.com>",
                           recipients=["other@example.org"], subject="Meeting",
                           message_id="<parent@example.com>", references="<root@example.com>",
                           body="Private", reply_to="other@example.org")
        self.reply = ["reply", "42", "--to", self.sender]
        self.send = ["send", self.sender, "--subject", "Meeting"]
        self.sent = "Email sent successfully to alice@example.com"
        self.stdin = io.StringIO("Thanks\n")
        self.enterContext(patch("sys.stdin", self.stdin))

    def test_search(self):
        server = Mock(return_value={"emails": [self.source]})
        result = run(["search", "Agenda", "--from", self.sender, "--limit", "5",
                      "--mailbox", "Work"], self.config, server)
        self.assertEqual(result, server.return_value)
        server.assert_called_once_with("list_emails_metadata", account_name="work",
                                     mailbox="Work", text="Agenda", from_address=self.sender,
                                     page_size=5)

    def test_latest(self):
        server = Mock(return_value={"emails": []})
        run(["search"], self.config, server)
        server.assert_called_once_with("list_emails_metadata", account_name="work",
                                     mailbox="INBOX", page_size=10)

    def test_read_without_marking_seen(self):
        server = Mock(return_value={"emails": [self.source]})
        self.assertEqual(run(["read", "42"], self.config, server), self.source)
        server.assert_called_once_with("get_emails_content", account_name="work",
                                      email_ids=["42"], mailbox="INBOX", mark_as_read=False)

    def test_send(self):
        server = Mock(return_value=self.sent)
        self.assertEqual(run(self.send, self.config, server), self.sent)
        server.assert_called_once_with("send_email", account_name="work",
                                      recipients=[self.sender], subject="Meeting", body="Thanks\n")

    def test_reply_only_to_sender_without_quoting(self):
        server = Mock(side_effect=[{"emails": [self.source]}, self.sent])
        run(self.reply + ["--mailbox", "Work"], self.config, server)
        self.assertEqual(server.call_args_list, [
            call("get_emails_content", account_name="work", email_ids=["42"],
                 mailbox="Work", mark_as_read=False),
            call("send_email", account_name="work", recipients=[self.sender],
                 subject="Re: Meeting", body="Thanks\n", in_reply_to="<parent@example.com>",
                 references="<root@example.com> <parent@example.com>"),
        ])

    def test_reply_falls_back_to_single_ancestor(self):
        self.source.update(references=None, in_reply_to="<root@example.com>", subject="Re: Hello")
        server = Mock(side_effect=[{"emails": [self.source]}, self.sent])
        run(self.reply, self.config, server)
        self.assertEqual(server.call_args.kwargs["subject"], "Re: Hello")
        self.assertEqual(server.call_args.kwargs["references"], "<root@example.com> <parent@example.com>")

    def test_reject_wrong_or_unsafe_source(self):
        for change in [dict(email_id="2"), dict(sender="eve@example.com"),
                       dict(sender="alice@example.com, eve@example.com"), dict(message_id=None),
                       dict(subject="Hi\nBcc: eve@example.com"), dict(message_id="<x@y> <a@b>"),
                       dict(references="bad\r\nBcc: eve@example.com")]:
            self.stdin.seek(0)
            server = Mock(return_value={"emails": [self.source | change]})
            with self.subTest(change=change), self.assertRaises(ValueError):
                run(self.reply, self.config, server)
            self.assertEqual(server.call_count, 1)

    def test_refuse_omitted_or_failed_result(self):
        for result in [{"emails": []}, {"emails": [self.source], "failed_ids": ["42"]}, "error"]:
            with self.assertRaises(ValueError):
                run(["read", "42"], self.config, Mock(return_value=result))

    def test_disabled_or_invalid_commands_never_call_server(self):
        server = Mock()
        for enabled in [None, False, "true", 1]:
            for args in [self.send, self.reply]:
                with self.assertRaises(ValueError):
                    run(args, dict(account="work", allow_send=enabled), server)
        for args in [["search", "--limit", "101"], ["read", "0"], ["read", "1,2"],
                     ["send", "alice@example.com,eve@example.com", "--subject", "Hi"],
                     ["send", self.sender, "--subject", "Hi\nBcc: x@example.com"]]:
            self.stdin.seek(0)
            with self.assertRaises(ValueError):
                run(args, self.config, server)
        with patch("sys.stdin", io.StringIO(" ")), self.assertRaises(ValueError):
            run(self.send, self.config, server)
        server.assert_not_called()

    def test_uncertain_send_is_never_retried(self):
        server = Mock(return_value="Email delivery [unknown]")
        with self.assertRaisesRegex(ValueError, "before retrying"):
            run(self.send, self.config, server)
        server.assert_called_once()

    def test_fastmcp_wrapped_send_result(self):
        server = Mock(return_value={"result": self.sent})
        self.assertEqual(run(self.send, self.config, server), self.sent)

    def test_bad_argument_does_not_echo_input(self):
        with self.assertRaises(ValueError) as raised:
            run(["reply", "42", "--bad", "Private"], self.config, Mock())
        self.assertNotIn("Private", str(raised.exception))
