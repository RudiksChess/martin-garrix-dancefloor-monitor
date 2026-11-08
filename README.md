# Martin Garrix — Dancefloor monitor

Tracks **DANCEFLOOR** for [Martin Garrix on eticket Guatemala](https://www.eticket.gt/paso1a.aspx?idevento=8542), event `8542`, section `51668`.

The event is listed for **November 13, 2026, at 8:00 p.m. in Guatemala (UTC−6)**, at Explanada 5. Monitoring ends when the event starts.

## Monitoring

- GitHub Actions checks every **5 minutes**, at minutes `02`, `07`, `12`, and so on through `57` of each hour. GitHub may delay scheduled runs, so this is a target cadence rather than a guaranteed detection time.
- The `monitor-state` branch stores the latest result and recent status changes. The default branch contains the checker and tests.
- When Dancefloor becomes available, GitHub Actions sends email directly to the configured recipients using Gmail SMTP. This works while the computer and Codex app are off.
- Delivery checkpoints are saved in `monitor-state/email-state.json` to avoid repeating an alert on every check. Each recipient is tracked independently so a partial failure can retry only the outstanding delivery.
- The checker only reads advertised availability. It never selects tickets, reserves inventory, enters checkout, or buys tickets.

Inspect the [workflow runs](https://github.com/RudiksChess/martin-garrix-dancefloor-monitor/actions/workflows/monitor.yml) or [latest status](https://github.com/RudiksChess/martin-garrix-dancefloor-monitor/blob/monitor-state/status.json).

## Availability rules

The event page loads its sections through the public guest API:

1. Request an anonymous guest token using the same endpoint as the site's `getGuestToken()` JavaScript.
2. Read `https://api.eticket.com.gt/v2/sections/event/8542`.
3. Match `DANCEFLOOR` and section `51668` and inspect the Boolean `isSoldOut` field.

| Result | Meaning |
| --- | --- |
| `available` | The matching section explicitly reports `isSoldOut: false`. |
| `sold_out` | The matching section explicitly reports `isSoldOut: true`. |
| `unknown` | The request failed, the section is missing or ambiguous, or the response schema changed. |
| `ended` | The scheduled monitoring window has ended. |

A listed price or positive `availablePricesQuantity` does **not** prove availability: both are present on the sold-out Dancefloor section. The page's static HTML also contains an unused `AGOTADO` template, so a text search is insufficient.

Availability can change between checks and is not a guarantee that a purchase will succeed. Guest credentials remain in memory and are never saved in results or committed.

## Run locally

Requires Python 3.9 or newer; no third-party Python packages are needed.

```sh
python3 monitor.py --output output/status.json
python3 -m unittest discover -s tests -v
```

The checker prints JSON. It exits `0` for a recognized availability status and `2` when availability could not be determined. Saved API response fixtures can be checked offline with `--input-json PATH`.

## Run or pause monitoring

Use **Actions → Monitor Dancefloor availability → Run workflow** for an immediate hosted check. Use **Disable workflow** to pause both hosted checks and email alerts.

The workflow's built-in GitHub token is used to publish status. No personal access token or ticket account password is required.

## Email configuration

Configure these under the repository's **Settings → Secrets and variables → Actions**:

| Type | Name | Purpose |
| --- | --- | --- |
| Variable | `SMTP_USERNAME` | Gmail address used to send alerts. |
| Variable | `ALERT_RECIPIENTS` | Comma-separated recipient email addresses. |
| Secret | `GMAIL_APP_PASSWORD` | App password for the sending Gmail account. |

Google requires 2-Step Verification to create an app password. Use a dedicated app password for this monitor and save it directly in GitHub Secrets. Never commit it or put it in chat. See [Google's instructions](https://support.google.com/accounts/answer/185833).

The workflow uses authenticated TLS to `smtp.gmail.com:465`. Select **Authenticate Gmail without sending an email** when manually running the workflow to validate credentials without sending a test message. Email is sent only for a fresh, explicit available observation. Sold-out, unknown, ended, and stale observations do not produce availability emails.

Missing required email configuration fails the run after saving availability and delivery checkpoints, so a green run cannot hide an absent app password. When the event has started, the workflow disables future checks even if publishing its final status or processing email checkpoints fails.

To preview the alert and check delivery, manually run **Actions → Send test Dancefloor email → Run workflow**. This sends one clearly labeled `[TEST]` email to each configured recipient, using the real alert format. It does not change the monitor's availability or delivery checkpoints and never runs on a schedule or code push.

The delivery record means the SMTP server accepted the message; it does not guarantee inbox delivery. Check spam filters if needed. SMTP cannot guarantee exactly-once delivery if a connection drops after acceptance or saving the checkpoint fails. After monitoring ends, revoke the dedicated app password.

## Running cost

Checks use GitHub's lightweight `ubuntu-slim` runner. Its published rate is **$0.002 per billed minute**, and each job is rounded up to a whole minute. As of setup on November 8, approximately 1,675 five-minute checks remain before the event starts: at one billed minute each, that is about **$3.35 before any included GitHub Actions allowance**. This is an estimate, not a cap; longer runs, retries, and manual runs add usage. The one-time expiry job uses `ubuntu-latest` to disable future checks. See [GitHub's current runner prices](https://docs.github.com/en/billing/reference/actions-runner-pricing).

Email uses the existing Gmail account and no separate paid mail provider. Once cloud email is verified, the companion chat schedule can be paused to eliminate recurring ChatGPT/Codex checks; GitHub detection and email do not use an AI model.

References: [event page](https://www.eticket.gt/paso1a.aspx?idevento=8542), [GitHub schedule behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule), [scheduled chat tasks](https://learn.chatgpt.com/docs/automations?surface=app).
