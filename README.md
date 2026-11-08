# Martin Garrix — Dancefloor monitor

Tracks **DANCEFLOOR** for [Martin Garrix on eticket Guatemala](https://www.eticket.gt/paso1a.aspx?idevento=8542), event `8542`, section `51668`.

The event is listed for **November 13, 2026, at 8:00 p.m. Guatemala time (UTC−6)**, at Explanada 5. Monitoring ends when the event starts.

## Primary monitor: Google Apps Script

The private [Apps Script project](https://script.google.com/u/1/home/projects/1ws29T51pibC8cPyAmWNCISsN7vVCmxqQTh5iU0y4qiYAIVlgHIeKb46S/edit) runs five-minute cloud checks and direct email alerts. Automatic operation was verified on November 8, 2026: Time-driven checks completed at **01:58:32 and 02:03:32 Guatemala time**, both with explicit sold-out observations. The new sender accepted a labeled test for both recipients at 01:57:57. The temporary companion chat backup has been deleted.

- The sender account is `rompich.rudik@gmail.com`.
- A new availability episode sends separate messages to `rompich.rudik@gmail.com` and `darlingnanin@gmail.com`.
- Checks and email run in Google's cloud while the computer and Codex app are off. The five-minute cadence is a target, not a guaranteed delivery time.
- Script Properties store the latest observation, last known availability, current availability episode, and accepted recipients. An unknown check preserves the known status and delivery episode. Each accepted recipient is saved immediately, so partial failures retry only the remaining recipient.
- The checker only reads advertised availability. It never selects tickets, reserves inventory, enters checkout, or buys tickets.
- At `2026-11-14T02:00:00Z`, the monitor removes only its own scheduled trigger and stops requesting inventory. Trigger removal still occurs if a previous checkpoint is corrupt.

The source is `apps-script/Code.gs`; the manifest is `apps-script/appsscript.json`. The project is private and needs no public web-app deployment, Gmail app password, or external email provider. Authorized Google scopes cover outbound requests, sending mail, and managing the script's own triggers. MailApp cannot read the Gmail inbox. [Google authorization](https://developers.google.com/apps-script/guides/services/authorization), [MailApp](https://developers.google.com/apps-script/reference/mail/mail-app).

## Operate and verify Apps Script

Open the private project in the intended sender account, save the source and manifest, and use the editor's function selector:

| Function | Behavior |
| --- | --- |
| `setupMonitor` | Requires Google authorization and a live, known availability result before installing one five-minute `runCheck` trigger. Replaces only that handler's triggers. If genuinely available, sends the real alert; never sends a test email. |
| `runCheck` | Performs a live check and may send real availability alerts. It is also the scheduled handler. |
| `getMonitorStatus` | Logs sanitized saved state without requesting tickets or sending email. |
| `sendTestEmail` | Sends clearly labeled `[TEST]` samples to both recipients. Run only when a test is explicitly requested. It does not request inventory or read or alter availability/delivery checkpoints. |

Use **Executions** to inspect results and confirm at least two actual **Time-driven** `runCheck` executions. A successful manual run does not establish scheduler health. Use **Triggers** to inspect or remove the `runCheck` trigger when pausing monitoring. Its failure notifications are set to **Notify me immediately**. Reapply that notification setting after rerunning `setupMonitor`, which recreates the trigger. Five-minute clock triggers are supported by [ClockTriggerBuilder](https://developers.google.com/apps-script/reference/script/clock-trigger-builder).

Network, schema, and mail failures visibly fail the execution. An unknown inventory result is saved before the failure is raised. Tokens remain in memory and are never logged or saved. The mail ledger records acceptance by MailApp, not guaranteed inbox delivery. A crash after acceptance but before checkpoint persistence may cause a duplicate; mail and state writes are not transactional.

Before each real email, the actual current time must remain before event start, and the observation must be no more than 20 minutes old, allowing up to 60 seconds of future clock skew. Sold-out, unknown, ended, and stale observations do not produce availability emails.

## Availability rules

The event page loads its sections through the public guest API:

1. Request an anonymous guest token using the site's `getGuestToken()` endpoint.
2. Read `https://api.eticket.com.gt/v2/sections/event/8542`.
3. Match `DANCEFLOOR` and section `51668` and inspect the Boolean `isSoldOut` field.

| Result | Meaning |
| --- | --- |
| `available` | The matching section explicitly reports `isSoldOut: false`. |
| `sold_out` | The matching section explicitly reports `isSoldOut: true`. |
| `unknown` | The request failed, the section is missing or ambiguous, or the response schema changed. |
| `ended` | The monitoring window has ended. |

A listed price or positive `availablePricesQuantity` does **not** prove availability: both are present on the sold-out Dancefloor section. The static page also contains an unused `AGOTADO` template, so a text search is insufficient. Availability can change between checks and does not guarantee that a purchase will succeed.

## Tests and local checks

Python 3.9 or newer and Node.js are sufficient; no third-party packages are needed.

```sh
python3 -m unittest discover -s tests -v
node tests/test_apps_script.js
```

The Node tests mock Apps Script services: they make no network requests and send no email. They cover strict detection, delivery deduplication and partial failures, setup gating, expiry, freshness, and isolated test-email behavior.

For an independent live, read-only Python check:

```sh
python3 monitor.py --output output/status.json
```

The checker prints JSON and exits `0` for recognized availability or `2` for an unknown result. Use `--input-json PATH` to classify a saved API response offline.

## GitHub standby and cutover

GitHub retains the Python checker, tests, and SMTP workflows as standby code. **The GitHub monitor is disabled** to prevent duplicate availability alerts. GitHub's five-minute scheduled runs had not been observed during setup despite successful manual/push runs; a valid cron configuration alone is insufficient proof of recurring operation.

The [GitHub workflow](https://github.com/RudiksChess/martin-garrix-dancefloor-monitor/actions/workflows/monitor.yml) and its `monitor-state` branch describe GitHub executions only. After cutover, they are historical standby records, not the current Apps Script status. Use Apps Script `getMonitorStatus` and Executions for current observations. The temporary companion chat watcher was deleted after Google recurrence and email delivery were verified.

Only reactivate GitHub after stopping Apps Script, unless an explicit coordinated fallback is implemented. Its SMTP configuration uses repository variables `SMTP_USERNAME`, `ALERT_RECIPIENTS`, and secret `GMAIL_APP_PASSWORD`. Keep passwords out of source and chat. The workflow's **Authenticate Gmail without sending an email** input validates credentials; the separate **Send test Dancefloor email** workflow sends labeled samples when manually requested. These SMTP settings are not used by Apps Script.

## Running cost

The Apps Script monitor uses the Google account's included service quotas, with no separate paid hosting or mail provider configured and no recurring AI-model calls. Current consumer quotas include 20,000 URL fetches per day, 100 email recipients per day, and 90 minutes of total trigger runtime per day. Five-minute checks using two requests each require about 576 URL fetches per day; mail is sent only for availability episodes. Two recipients consume two recipient units per complete alert. Limits are shared with other scripts in the account and may change. [Google quotas](https://developers.google.com/apps-script/guides/services/quotas).

The GitHub standby uses `ubuntu-slim`, whose published rate is $0.002 per billed minute, with each job rounded up to a whole minute. Leaving its five-minute schedule running could consume roughly $3.35 before included allowance over the original remaining monitoring window; disabled workflows incur no runner usage. [GitHub runner prices](https://docs.github.com/en/billing/reference/actions-runner-pricing).
