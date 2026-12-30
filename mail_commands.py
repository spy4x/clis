"""Email commands for mcp-email-server 1.13.1."""

import argparse
import re
import sys
from email.errors import HeaderParseError
from email.policy import default


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse may include private input in its default diagnostics.
        raise ValueError(f"Invalid arguments. See {self.prog} --help.")


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def _line(value):
    if not isinstance(value, str) or not value.strip() or _CONTROL.search(value):
        raise ValueError("Expected a nonempty single line.")
    return value


def _address(value):
    try:
        header = default.header_factory("From", _line(value))
        if not header.defects and len(header.addresses) == 1 and not header.groups[0].display_name:
            address = header.addresses[0]
            if address.username and address.domain:
                return address.addr_spec
    except (HeaderParseError, IndexError, ValueError):
        pass
    raise ValueError("Expected a single email address.")


def _thread(source, recipient):
    """Use only the approved sender and simple, single-line thread identifiers."""
    if _address(source.get("sender")) != recipient:
        raise ValueError("The recipient must match the original sender.")
    parent = _line(source.get("message_id"))
    ancestors = source.get("references") or source.get("in_reply_to") or ""
    ids = (_line(ancestors).split() if ancestors else []) + [parent]
    for item in ids:
        if not re.fullmatch(r"<[^<>@\s]+@[^<>@\s]+>|[^<>@\s]+@[^<>@\s]+", item):
            raise ValueError("Invalid message ID in reply thread.")
    return dict(in_reply_to=parent, references=" ".join(ids))


def _accounts(config):
    """Map each account to its settings. The default keeps its own top-level allow_send."""
    default_name = _line(config.get("account"))
    extra = config.get("accounts", {})
    if (not isinstance(extra, dict) or default_name in extra
            or not all(name.strip() and not _CONTROL.search(name) and isinstance(value, dict)
                       for name, value in extra.items())):
        raise ValueError("Fix email.accounts in ~/.config/clis/config.json: map each extra account "
                         "name to an object, without the default account.")
    return default_name, {**extra, default_name: config}


def run(args: list[str], config: dict, call):
    parser = Parser(prog="email", description="Search, read and send plain-text mail.",
                    epilog="Every command takes --account NAME to open another configured mailbox.")
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("search", help="Search headers and body or list recent mail.")
    search.add_argument("query", nargs="?")
    search.add_argument("--from", dest="sender")
    search.add_argument("--limit", type=int, default=10, help="1–100 messages (default 10)")
    read = commands.add_parser("read", help="Read a message without marking it seen.")
    reply = commands.add_parser("reply", help="Reply only to the sender with text from stdin.")
    send = commands.add_parser("send", help="Send text from stdin to one address.")
    for command in (search, read, reply, send):
        command.add_argument("--account", help="Configured account (default: the one in the config)")
    for command in (search, read, reply):
        command.add_argument("--mailbox", default="INBOX")
    for command in (read, reply):
        command.add_argument("id", help="IMAP UID from search")
    reply.add_argument("--to", required=True)
    send.add_argument("to")
    send.add_argument("--subject", required=True)
    options = parser.parse_args(args)

    default_name, accounts = _accounts(config)
    account = default_name if options.account is None else options.account
    if account not in accounts:
        raise ValueError("Unknown account. Configured: " + ", ".join(sorted(accounts)))
    if options.command == "search":
        if not 1 <= options.limit <= 100:
            raise ValueError("Choose a limit from 1 to 100.")
        filters = {}
        if options.query is not None:
            filters["text"] = _line(options.query)
        if options.sender is not None:
            filters["from_address"] = _line(options.sender)
        return call("list_emails_metadata", account_name=account, mailbox=_line(options.mailbox),
                    page_size=options.limit, **filters)

    if options.command in ("send", "reply"):
        if accounts[account].get("allow_send") is not True:
            raise ValueError("Email sending is disabled.")
        if _address(options.to) != options.to:
            raise ValueError("Use a single bare recipient address.")

    thread = {}
    if options.command in ("read", "reply"):
        if not re.fullmatch(r"[1-9][0-9]{0,9}", options.id) or int(options.id) >= 2**32:
            raise ValueError("Use an IMAP UID from search.")
        result = call("get_emails_content", account_name=account, email_ids=[options.id],
                      mailbox=_line(options.mailbox), mark_as_read=False)
        emails = result.get("emails") if isinstance(result, dict) else None
        if (not isinstance(emails, list) or len(emails) != 1 or not isinstance(emails[0], dict)
                or emails[0].get("email_id") != options.id or result.get("failed_ids")
                or result.get("content_omitted")):
            raise ValueError("Could not retrieve the requested message.")
        source = emails[0]
        if options.command == "read":
            return source
        thread = _thread(source, options.to)
        subject = _line(source.get("subject") or "Re:")
        if not subject.lower().startswith("re:"):
            subject = "Re: " + subject
    else:
        subject = _line(options.subject)

    body = sys.stdin.read(1_048_577)
    if not body.strip() or len(body.encode()) > 1_048_576:
        raise ValueError("Supply a nonempty message of at most 1 MiB on stdin.")
    result = call("send_email", account_name=account, recipients=[options.to], subject=subject,
                  body=body, **thread)
    if isinstance(result, dict):
        result = result.get("result")
    expected = re.escape("Email sent successfully to " + options.to)
    receipt = expected + r"(?:\. Message-Id: <[^<>@\s]+@[^<>@\s]+>)?"
    if not isinstance(result, str) or _CONTROL.search(result) or not re.fullmatch(receipt, result):
        raise ValueError("Delivery uncertain. Check sent mail before retrying.")
    return result
