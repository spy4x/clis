# Shell and MCP measurements

23 December 2026, Linux x86-64, shared machine under varying load. These are wall-clock
medians and byte counts. Bytes describe serialized payloads, not model tokens.
Some clients defer tool discovery. No model context or billing telemetry was collected.

## Mail over the same live account

All three paths started a fresh process and used the same stdio launcher for
[mcp-email-server 1.13.1](https://github.com/Wh1isper/mcp-email-server).
The query returned no matches. Three rounds rotated the order ABC, BCA, CAB.
The timer included startup, network and exit. Only read operations ran on live mail.

| Path | Median | Result bytes |
| --- | ---: | ---: |
| A. Direct stdio client | 3.814 s | 117 |
| B. [MCPorter 0.20.0](https://github.com/openclaw/mcporter) | 4.285 s | 118 |
| C. This email command | 3.746 s | 89 |

A called initialize, notifications/initialized and tools/call, counting the returned
text field alone. B and C count stdout. Use a configured test account and the same
launcher under the name email in MCPorter. The direct call uses B's tool and arguments.

```sh
mcporter call email.list_emails_metadata account_name=personal mailbox=INBOX \
  from_address=cli-benchmark-nobody@example.invalid page_size=1 --output json
email search --from cli-benchmark-nobody@example.invalid --limit 1
```

A separate discovery request returned 18 tools, 36,777 bytes for the compact JSON array.
C asks for no tool list. The difference between A and C is small compared with host
variation. An earlier run under heavier load took 6.5 s direct and 9.1 s via MCPorter.
The new commands keep the existing delivery controls and validate the recipient.
MCPorter is useful for exploring an unfamiliar server. Its pooled daemon was not tested.

## Local mail fixture

[Himalaya 3.0.0](https://github.com/pimalaya/himalaya/releases/tag/v3.0.0) used an
isolated Maildir with one 164-byte message and a loopback SMTP sink. No remote IMAP.
Each CLI invocation started fresh. The native MCP server stayed open. Medians in ms
over 20 requests per operation, five for delivery.

| Operation | CLI | Warm MCP |
| --- | ---: | ---: |
| Search | 37 | 12 |
| Read | 39 | 17 |
| Preview reply | 44 | 4 |
| Send reply | 55 | 4 |

All ten SMTP captures had the expected recipient, subject, In-Reply-To and References.
The default MCP server refused delivery. With sending enabled it marked the message
answered, as did the CLI. For stdin omit the body option. Passing a dash as the body
produced a literal dash. Himalaya is a good standalone choice for a new mailbox.
Switching an existing deployment would require recreating its local policy and alerts.

## Calendar and tasks

An isolated Radicale 3.9.4 calendar contained 20 timed events and five tasks.
[caldav-cli 0.7.3](https://github.com/radiosilence/caldav-cli/releases/tag/v0.7.3)
listed all events in 278 ms from a fresh process (seven runs, 19,598 stdout bytes).
Its help and schema lacked tasks. Its MCP interface initialized and listed tools in
80 ms versus 1,974 ms for [caldav-mcp 3.1.0](https://github.com/spy4x/caldav-mcp).
With both servers warm, 15 alternating event queries returned the same 20 summaries
in order, in 153 and 68 ms respectively. Both made one PROPFIND and one REPORT.

A separate boundary fixture tested these commands with fresh processes three times
each. Today, week and event search took 533, 553 and 555 ms. Open, overdue and task
search took 592, 591 and 587 ms. The checks included midnight crossings, the eighth
day, all-day tasks due today and completed tasks. Keep the backend that supports both.

## Telegram

Compared the [existing personal account command](https://github.com/spy4x/dotfiles/blob/23357a2/tools/telegram.ts)
with [tg-cli 0.5.1](https://github.com/miolamio/tg-cli) using isolated homes without
network access. One warm-up and five fresh processes measured rejection of empty
stdin at 880 and 1,348 ms respectively. The ranges overlap. This measures startup
and validation only. No authenticated delivery benchmark ran. The existing command
already searches personal dialogs and reads message bodies from stdin. Keep it.
