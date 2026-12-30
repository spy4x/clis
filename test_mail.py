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

    def test_account_option_selects_mailbox_for_every_command(self):
        self.config["accounts"] = {"side": {"allow_send": True}}
        for args, replies in [(["search"], [{"emails": []}]),
                              (["read", "42"], [{"emails": [self.source]}]),
                              (self.reply, [{"emails": [self.source]}, self.sent]),
                              (self.send, [self.sent])]:
            self.stdin.seek(0)
            server = Mock(side_effect=replies)
            with self.subTest(args=args):
                run(args + ["--account", "side"], self.config, server)
                self.assertEqual([c.kwargs["account_name"] for c in server.call_args_list],
                                 ["side"] * len(replies))

    def test_default_account_can_be_named(self):
        server = Mock(return_value=self.sent)
        run(self.send + ["--account", "work"], self.config, server)
        self.assertEqual(server.call_args.kwargs["account_name"], "work")

    def test_sending_permission_belongs_to_each_account(self):
        server = Mock()
        for side in [{}, {"allow_send": False}, {"allow_send": "true"}]:
            self.config["accounts"] = {"side": side}
            for args in [self.send, self.reply]:
                with self.subTest(side=side, args=args), self.assertRaisesRegex(ValueError, "disabled"):
                    run(args + ["--account", "side"], self.config, server)
        config = {"account": "work", "allow_send": False, "accounts": {"side": {"allow_send": True}}}
        for args in [self.send, self.reply]:
            with self.assertRaisesRegex(ValueError, "disabled"):
                run(args, config, server)
        server.assert_not_called()

    def test_unknown_account_lists_configured_names_without_calling_server(self):
        self.config["accounts"] = {"side": {}}
        server = Mock()
        for args in [["search"], ["read", "42"], self.reply, self.send]:
            with self.subTest(args=args), self.assertRaises(ValueError) as raised:
                run(args + ["--account", "Private"], self.config, server)
            self.assertIn("side, work", str(raised.exception))
            self.assertNotIn("Private", str(raised.exception))
        with self.assertRaisesRegex(ValueError, "Unknown account"):
            run(self.send + ["--account", ""], self.config, server)
        server.assert_not_called()

    def test_refuse_invalid_accounts_config(self):
        server = Mock()
        for accounts in [["side"], {"side": True}, {"work": {"allow_send": False}}, {"a\nb": {}}, {" ": {}}]:
            self.config["accounts"] = accounts
            with self.subTest(accounts=accounts), self.assertRaisesRegex(ValueError, "config.json"):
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

    def test_reply_preserves_unicode_subject(self):
        self.source["subject"] = "Re: Lunch\u00a0invitation 👩\u200d🍳"
        server = Mock(side_effect=[{"emails": [self.source]}, self.sent])
        run(self.reply, self.config, server)
        self.assertEqual(server.call_args.kwargs["subject"], self.source["subject"])

    def test_reject_header_controls_and_line_separators(self):
        server = Mock()
        for char in ("\r", "\n", "\x00", "\x7f", "\x85", "\u2028", "\u2029"):
            with self.subTest(char=char), self.assertRaises(ValueError):
                run(self.send[:-1] + ["Lunch" + char + "invitation"], self.config, server)
        server.assert_not_called()

    def test_accept_receipt_with_message_id(self):
        receipt = self.sent + ". Message-Id: <123@example.com>"
        server = Mock(return_value={"result": receipt})
        self.assertEqual(run(self.send, self.config, server), receipt)

    def test_reject_missing_wrong_or_extra_receipt_recipient(self):
        for receipt in ["Email sent successfully to ", "Email sent successfully to eve@example.com",
                        self.sent + ".org", self.sent + ", eve@example.com",
                        self.sent + ". Message-Id: ", self.sent + ". Message-Id: <a@b>\nerror"]:
            self.stdin.seek(0)
            server = Mock(return_value=receipt)
            with self.subTest(receipt=receipt), self.assertRaisesRegex(ValueError, "before retrying"):
                run(self.send, self.config, server)
            server.assert_called_once()
