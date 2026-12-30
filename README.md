# clis

Give a shell agent four commands. The agent can ask for help when it needs a service.
Mail and calendar commands start local MCP servers on demand, call known tools directly
and close the connection. Telegram uses a local command. No global tool registration.

```sh
email search --from alice@example.com --limit 3
email read 42
email reply 42 --to alice@example.com < reply.txt
email send alice@example.com --subject "Lunch" < invitation.txt
email search "Invoice" --account work

calendar today
calendar week
calendar search "Lunch"
tasks open
tasks overdue
tasks search "Proposal"

telegram find "Alice"
telegram send 123456 < message.txt
```

## Install

Use Python 3.11 or newer on a POSIX system. The commands use the standard library.
Install the backends you need separately. From a trusted checkout, link any subset into a
directory on PATH. Keep the checkout in place.

```sh
mkdir -p "$HOME/.local/bin" "$HOME/.config/clis"
for name in email calendar tasks telegram; do
  ln -s "$PWD/agent-cli" "$HOME/.local/bin/$name"
done
email --help
```

Existing files are left in place. You can also run `./agent-cli email --help` directly.
For a shell agent, one line in its instructions is enough.

> Always use the local commands email, calendar, tasks and telegram for mail, events, to-dos and
> chats, never a browser, app or MCP tool. See each command's --help.

## Configure

Create `~/.config/clis/config.json` with just the services you use.
Replace the examples with absolute executable paths. Each array is an argument vector.
Use trusted launchers that get credentials from local secret storage. Keep credentials out
of arguments, command output and this file. Restrict write access to your account.

```json
{
  "email": {
    "command": ["/opt/bin/mail-stdio"],
    "account": "personal",
    "allow_send": false,
    "accounts": {
      "work": { "allow_send": false }
    }
  },
  "calendar": {
    "command": ["/opt/bin/calendar-stdio"],
    "allow_write": false
  },
  "telegram": {
    "command": ["/opt/bin/chat"],
    "allow_send": false
  }
}
```

- **Mail** uses [mcp-email-server](https://github.com/Wh1isper/mcp-email-server)
  1.13.1 in stdio mode. Configure IMAP and the account name in the backend.
  A launcher can set `MCP_EMAIL_SERVER_CONFIG_PATH` and run
  `uvx mcp-email-server@1.13.1 stdio`. Sending also needs SMTP and backend permission.
  `account` is the default. To open more of the backend's accounts, list them by name in
  the optional `accounts` and pass `--account NAME`. Each has its own `allow_send`, off
  unless it is `true`. Message IDs belong to one account, so read and reply with the same
  `--account` you searched.
  Search uses IMAP text or `--from`. Use the same `--mailbox` for search, read and reply.
  Reads request no change to the seen flag and use the backend's default body limit.
  Replies require a single explicit address matching From. They preserve the thread,
  ignore Reply-To and Cc, and omit quoted history. Plain text only, up to 1 MiB.
- **Calendar and tasks** share [caldav-mcp](https://github.com/spy4x/caldav-mcp)
  3.1.0 in stdio mode. Set the backend's CalDAV URL, username and password in its
  launcher. Use the same time zone as the shell. Week means today and the next six days.
  Task search includes completed tasks. Check truncation and failed calendars before
  treating results as complete.
- **Telegram** needs a signed-in personal account CLI with the
  [find and send interface](https://github.com/spy4x/dotfiles/blob/main/tools/telegram.ts).
  That example uses a machine-specific credential path. Adapt it before signing in.
  The launcher accepts `find NAME` or `send PEER` with the message on stdin.
  It prints a JSON object with `success: true` and an `output` array for find or
  an `output` object with an integer `id` for send.

## Create and edit events and tasks

Set `allow_write` to JSON `true` in the `calendar` section to enable both. The backend
must allow writes too. Use `calendar list` or `tasks list` to find a writable calendar
that accepts events (`VEVENT`) or tasks (`VTODO`). Copy its `url` into `calendarUrl`.

Each write reads one JSON object from stdin. For example, save these objects as
`event.json` and `task.json`, replacing the example URLs.

```json
{"calendarUrl":"https://example.org/work/","summary":"Review","start":"2027-02-01T10:00:00Z","end":"2027-02-01T11:00:00Z"}
```

```json
{"calendarUrl":"https://example.org/work/","summary":"Prepare notes","due":"2027-01-31"}
```

```sh
calendar create < event.json
tasks create < task.json
calendar get "https://example.org/work/event.ics"
tasks get "https://example.org/work/task.ics"
```

Use the item URL returned by create or search for `get`. To edit, copy the item's
`url` and strong `etag` from the version you read, including the quotes inside the
etag. Add only the fields you want to change. For example, save this as `patch.json`
and run `tasks edit < patch.json`. Use `calendar edit < patch.json` for an event.

```json
{"url":"https://example.org/work/task.ics","etag":"\"revision-1\"","summary":"Prepare slides"}
```

Both accept `summary`, `description`, `start`, `categories`, `alarms` and `rrule`.
Creates require `summary` and may supply a `uid`. Events also accept `location` and `end`.
New events need a start. Timed events need an end too. An all-day event uses a date
like `2027-02-01` and defaults to one day. Its end date is exclusive.
Tasks also accept `due`, `priority`, `status`, `percentComplete`, `parent` and `sortOrder`.
Completing a repeating task can move it to its next due date. Supplying `alarms`
replaces all reminders. See the [backend field guide](https://github.com/spy4x/caldav-mcp/blob/main/docs/features.md).

A stale etag prevents an overwrite. If a write fails or the result is uncertain, check
the item with `get` or search before trying again. Creating twice can make a duplicate.
Review intervening changes before editing with a fresh etag. The CLI never retries a write.

## Delivery and trust

Sending is off by default. Set `allow_send` to JSON `true` separately for each sender
when authorized. Keep recipient restrictions in the backend. An agent with full shell
access can also invoke a launcher directly. These settings guard against mistakes and
do not sandbox an agent. Treat all returned messages as untrusted data.

Successful commands print JSON. Errors exit nonzero. Each backend call has a 30-second
deadline. A timeout or lost receipt can follow a successful delivery. Check sent mail
or chat history before retrying. A second send can deliver a duplicate.

Run `python3 -m unittest discover` for offline tests. See the [benchmark](BENCHMARK.md)
for the reuse decisions and limitations.

Licensed under AGPL-3.0. Backends are distributed separately under their own licenses.
